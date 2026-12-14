"""Fit only on the development templates of the external synthetic study."""

from collections import defaultdict
import json
from pathlib import Path
import random
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.deid import recognizers as recog, context_tagger as tag  # noqa: E402
from evaluate_external import selection, load_dataset, GOLD_MAP  # noqa: E402


def partitions(data):
    import hashlib

    old = set(selection(len(data)))
    rows = sorted(set(range(len(data))) - old)

    def group(i):
        return str(data[i]["template_id"])

    groups = sorted(
        {group(i) for i in rows}, key=lambda k: hashlib.sha256(("deid-v2-template:" + k).encode()).hexdigest()
    )
    dev = set(groups[: len(groups) * 2 // 3])
    train = [i for i in rows if group(i) in dev]
    test = [i for i in rows if group(i) not in dev]
    if set(data[i]["full_text"] for i in train) & set(data[i]["full_text"] for i in test):
        raise ValueError("Repeated text across the train and evaluation sets")
    if (len(train), len(test)) != (639, 361):
        raise ValueError("Changed sample")
    return train, test


def sample(row):
    text = row["full_text"]
    tokens, inputs = tag.features(text, recog._spacy_entities(text, "en"))
    gold = [0] * len(tokens)
    for e in row["spans"]:
        label = GOLD_MAP.get(e["entity_type"])
        if label == "PHONE":
            label = "PHONE_INTL"
        if label not in tag.LABELS:
            continue
        positions = [
            i for i, m in enumerate(tokens) if e["start_position"] <= m.start() < m.end() <= e["end_position"]
        ]
        for offset, i in enumerate(positions):
            gold[i] = tag.STATES.index(("I-" if offset else "B-") + label)
    return inputs, gold


def train(data):
    dev, _ = partitions(data)
    if recog._get_nlp("en") is None:
        raise RuntimeError("Missing spaCy language model")
    samples = [sample(data[i]) for i in dev]
    n = len(tag.STATES)
    weights = defaultdict(lambda: np.zeros(n))
    totals = defaultdict(lambda: np.zeros(n))
    transition = np.zeros((n, n))
    transition_sum = np.zeros_like(transition)
    rng = random.Random(173)
    steps = 0
    for _ in range(10):
        rng.shuffle(samples)
        for inputs, gold in samples:
            steps += 1
            guess = tag.viterbi(inputs, weights, transition)
            for i, (keys, a, b) in enumerate(zip(inputs, gold, guess, strict=True)):
                if a != b:
                    for key in keys:
                        weights[key][a] += 1
                        weights[key][b] -= 1
                        totals[key][a] += steps
                        totals[key][b] -= steps
                if i and (a != b or gold[i - 1] != guess[i - 1]):
                    transition[gold[i - 1], a] += 1
                    transition[guess[i - 1], b] -= 1
                    transition_sum[gold[i - 1], a] += steps
                    transition_sum[guess[i - 1], b] -= steps
    model = {
        "states": list(tag.STATES),
        "steps": steps,
        "weights": {k: np.round(v - totals[k] / steps, 5).tolist() for k, v in sorted(weights.items())},
        "transitions": np.round(transition - transition_sum / steps, 5).tolist(),
    }
    return model


if __name__ == "__main__":
    data = load_dataset(Path(sys.argv[1]))
    result = train(data)
    with Path(sys.argv[2]).open("x") as f:
        json.dump(result, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    print("Training steps", result["steps"], "feature keys", len(result["weights"]))
