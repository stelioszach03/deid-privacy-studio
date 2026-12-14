"""Offline verifier for the optional internal development ablation. Standard library only."""

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "artifacts/development-attention/results.json"


def check(ok):
    if not ok:
        raise ValueError("Inconsistent internal attention comparison")


def metrics(items):
    tp, fp, fn = map(sum, zip(*items))
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=tp / (tp + fp),
        recall=tp / (tp + fn),
        f1=2 * tp / (2 * tp + fp + fn),
    )


def verify(study, draws=5000):
    plan = json.loads((ROOT / "artifacts/template-comparison-v2/protocol.json").read_bytes())["plan"]
    check(study["source_sha256"] == plan["corpus_sha256"])
    check(
        study["script_sha256"]
        == hashlib.sha256((ROOT / "scripts/attention_study.py").read_bytes()).hexdigest()
    )
    check((len(study["training"]), len(study["development"])) == (414, 225))
    check(sorted(study["training"] + study["development"]) == sorted(plan["training_indices"]))
    check(
        (study["epochs"], study["batch"], study["dimension"], study["threads"], study["device"])
        == (12, 16, 32, 1, "cpu")
    )
    check(study["targets"] == ["ADDRESS", "DATE", "GPE", "ORG", "PERSON", "PHONE"])
    template = study["template_ids"]
    check(len(template) == 225 and len(set(template)) == 46)
    order = [(seed, name) for seed in (173, 174, 175) for name in ("linear", "encoder")]
    check([(r["seed"], r["model"]) for r in study["runs"]] == order)
    reference = None
    groups = defaultdict(lambda: [0] * 18)
    for k, row in enumerate(study["runs"]):
        rows = row["document_counts"]
        check(
            len(rows) == 225
            and all(
                len(triple) == 3 and all(type(x) is int and x >= 0 for x in triple) for triple in rows
            )
        )
        check(metrics(rows) == row["strict"])
        labels = [tp + fn for tp, _, fn in rows]
        check(sum(labels) == 371 and (reference is None or labels == reference))
        reference = labels
        for group, triple in zip(template, rows, strict=True):
            for offset, value in enumerate(triple):
                groups[group][3 * k + offset] += value
    observed = [row["strict"]["f1"] for row in study["runs"]]
    linear, encoder = mean(observed[::2]), mean(observed[1::2])
    rng = random.Random(7392)
    clusters = list(groups.values())
    sampled = []
    for _ in range(draws):
        # A template draw is shared across all six fits. Recompute F1 per fit before averaging.
        total = list(map(sum, zip(*rng.choices(clusters, k=len(clusters)))))
        scores = [
            2 * tp / (2 * tp + fp + fn) for tp, fp, fn in (total[k : k + 3] for k in range(0, 18, 3))
        ]
        sampled.append(mean(scores[1::2]) - mean(scores[::2]))
    sampled.sort()
    return dict(
        linear=linear,
        encoder=encoder,
        delta=encoder - linear,
        p025=sampled[(draws * 25 + 999) // 1000 - 1],
        p975=sampled[(draws * 975 + 999) // 1000 - 1],
    )


if __name__ == "__main__":
    print(json.dumps(verify(json.loads(RESULTS.read_bytes())), indent=2))
