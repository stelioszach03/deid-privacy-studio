"""Optional CPU ablation confined to the previous study's 639 development IDs."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from train_context import sample, tag, recog  # noqa: E402
from evaluate_external import DATA_SHA, GOLD_MAP  # noqa: E402
from verify_context import rates  # noqa: E402

SEEDS = (173, 174, 175)
EPOCHS, BATCH, DIM = 12, 16, 32
IDS_SHA = "ac4c8d25404774954feac8b8d871e7786b0676022fdc8b9a41bbec224a5433b5"
TAGS = len(tag.STATES)
TARGETS = {x if x != "PHONE_INTL" else "PHONE" for x in tag.LABELS}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def eligible():
    protocol = ROOT / "artifacts/template-comparison-v2/protocol.json"
    ids = json.loads(protocol.read_bytes())["plan"]["training_indices"]
    if sha(json.dumps(ids, separators=(",", ":")).encode()) != IDS_SHA or len(set(ids)) != 639:
        raise ValueError("Unexpected development IDs")
    return ids


def split(data):
    ids = eligible()
    if set(data) != set(ids):
        raise ValueError("Expected exactly the original development IDs")

    def group(i):
        return data[i]["template_id"]

    groups = sorted(
        {group(i) for i in ids}, key=lambda x: sha(("deid-development-attention-v1:" + str(x)).encode())
    )
    train = [i for i in ids if group(i) in groups[:92]]
    test = [i for i in ids if group(i) in groups[92:]]
    if (len(groups), len(train), len(test)) != (138, 414, 225):
        raise ValueError("Unexpected template split")
    if {data[i]["full_text"] for i in train} & {data[i]["full_text"] for i in test}:
        raise ValueError("Duplicated development text")
    return train, test


def build_vocab(train):
    return {
        k: i + 1 for i, k in enumerate(sorted({k for row in train for keys in row[0] for k in keys}))
    }


def pack(rows, vocab):
    seq_len = max(len(x) for x, _ in rows)
    width = max(len(keys) for x, _ in rows for keys in x)
    x = np.zeros((len(rows), seq_len, width), dtype=np.int64)
    y = np.full((len(rows), seq_len), -100, dtype=np.int64)
    for i, (features, gold) in enumerate(rows):
        if not features or len(features) != len(gold):
            raise ValueError("Empty or misaligned inputs")
        y[i, : len(gold)] = gold
        for j, keys in enumerate(features):
            x[i, j, : len(keys)] = [vocab.get(k, 0) for k in keys]
    return torch.from_numpy(x), torch.from_numpy(y)


class Classifier(nn.Module):
    def __init__(self, size, attention):
        super().__init__()
        self.embedding = nn.Embedding(size + 1, DIM, padding_idx=0)
        self.classifier = nn.Linear(DIM, TAGS)
        self.layer = (
            nn.TransformerEncoderLayer(
                DIM,
                4,
                dim_feedforward=64,
                batch_first=True,
                norm_first=True,
                dropout=0.1,
            )
            if attention
            else None
        )

    def forward(self, x, mask):
        h = self.embedding(x).sum(2) / x.ne(0).sum(2, keepdim=True).clamp(min=1).sqrt()
        pos = torch.arange(x.shape[1])[:, None] * torch.exp(
            -math.log(10000) * torch.arange(0, DIM, 2) / DIM
        )
        h = h + torch.stack([pos.sin(), pos.cos()], dim=2).reshape(1, x.shape[1], DIM)
        if self.layer is not None:
            h = self.layer(h, src_key_padding_mask=mask)
        return self.classifier(h)


def train_model(rows, vocab, seed, attention):
    torch.manual_seed(seed)
    net = Classifier(len(vocab), attention)
    x, y = pack(rows, vocab)
    weights = torch.bincount(y[y >= 0], minlength=TAGS).clamp(min=1).float().rsqrt()
    loss_fn = nn.CrossEntropyLoss(weight=weights, ignore_index=-100)
    opt = torch.optim.AdamW(net.parameters(), lr=0.003, weight_decay=0.01)
    order = torch.Generator().manual_seed(seed)
    for _ in range(EPOCHS):
        for group in torch.randperm(len(rows), generator=order).split(BATCH):
            opt.zero_grad(set_to_none=True)
            logits = net(x[group], y[group].eq(-100))
            loss = loss_fn(logits.transpose(1, 2), y[group])
            if not torch.isfinite(loss):
                raise ValueError("Non-finite training loss")
            loss.backward()
            opt.step()
    return net.eval()


def spans(text, scores):
    tokens = list(tag.TOKEN.finditer(text))
    if len(tokens) != len(scores):
        raise ValueError("Unaligned token scores")
    path = tag.viterbi(
        [[i] for i in range(len(tokens))], dict(enumerate(scores)), np.zeros((TAGS, TAGS))
    )
    result = set()
    for i, state in enumerate(path):
        if not state % 2:
            continue
        j = i + 1
        while j < len(path) and path[j] == state + 1:
            j += 1
        label = tag.STATES[state][2:]
        result.add((tokens[i].start(), tokens[j - 1].end(), "PHONE" if label == "PHONE_INTL" else label))
    return result


@torch.no_grad()
def evaluate(net, rows, vocab, data, test):
    x, y = pack(rows, vocab)
    scores = net(x, y.eq(-100)).numpy()
    counts = []
    for idx, (inputs, _), values in zip(test, rows, scores, strict=True):
        doc = data[idx]
        predicted = spans(doc["full_text"], values[: len(inputs)])
        gold = {
            (e["start_position"], e["end_position"], GOLD_MAP[e["entity_type"]])
            for e in doc["spans"]
            if GOLD_MAP.get(e["entity_type"]) in TARGETS
        }
        counts.append([len(predicted & gold), len(predicted - gold), len(gold - predicted)])
    return counts


def run(dataset):
    raw = dataset.read_bytes()
    if sha(raw) != DATA_SHA:
        raise ValueError("Changed source")
    source = json.loads(raw)
    data = {i: source[i] for i in eligible()}
    del source, raw
    train, test = split(data)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if recog._get_nlp("en") is None:
        raise ValueError("Install the pinned English model")
    train_rows = [sample(data[i]) for i in train]
    vocab = build_vocab(train_rows)
    models = []
    for seed in SEEDS:
        for attention in [False, True]:
            started = perf_counter()
            net = train_model(train_rows, vocab, seed, attention)
            info = dict(
                seed=seed,
                model="encoder" if attention else "linear",
                parameters=sum(p.numel() for p in net.parameters()),
                training_seconds=round(perf_counter() - started, 4),
            )
            models.append((info, net))
            print("Trained", info, flush=True)
    # All six fits finish before any evaluation features are extracted.
    test_rows = [sample(data[i]) for i in test]
    results = []
    for info, net in models:
        counts = evaluate(net, test_rows, vocab, data, test)
        info["strict"] = rates(list(map(sum, zip(*counts))))
        print(info["model"], info["seed"], info["strict"], flush=True)
        results.append({**info, "document_counts": counts})
    return dict(
        device="cpu",
        threads=1,
        source_sha256=DATA_SHA,
        script_sha256=sha(Path(__file__).read_bytes()),
        packages={
            p: importlib.metadata.version(p) for p in ["torch", "spacy", "en-core-web-sm", "numpy"]
        },
        seed_list=list(SEEDS),
        epochs=EPOCHS,
        batch=BATCH,
        dimension=DIM,
        vocabulary=len(vocab),
        training=train,
        development=test,
        template_ids=[data[i]["template_id"] for i in test],
        targets=sorted(TARGETS),
        runs=results,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Use a new output")
    value = run(args.dataset)
    with args.out.open("x") as f:
        json.dump(value, f, separators=(",", ":"), sort_keys=True, allow_nan=False)
        f.write("\n")
