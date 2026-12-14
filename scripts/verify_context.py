"""Recalculate the paired report from public counts with only Python's standard library."""

from collections import Counter, defaultdict
from pathlib import Path
import argparse
import hashlib
import json
import math
import random

ROOT = Path(__file__).resolve().parents[1]
MODES = ("baseline", "candidate")


def ensure(ok):
    if not ok:
        raise ValueError("Inconsistent comparison record")


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None


def rates(c):
    tp, fp, fn = c
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=tp / (tp + fp) if tp + fp else None,
        recall=tp / (tp + fn) if tp + fn else None,
        f1=f1(*c),
    )


def report(rows, plan):
    ensure([r["index"] for r in rows] == plan["evaluation_indices"])
    ensure(len(set(plan["training_indices"]) & set(plan["evaluation_indices"])) == 0)
    groups = defaultdict(lambda: [0] * 6)
    unsupported = Counter()
    labels = sorted(set(plan["gold_map"].values()))
    for r in rows:
        ensure(set(r) == {"baseline", "candidate", "unsupported", "template", "index"})
        ensure(type(r["template"]) is int)
        unsupported.update(r["unsupported"])
        ensure(set(r["baseline"]["counts"]).union(r["candidate"]["counts"]).issubset(labels))
        for k in labels:
            a, b = [r[m]["counts"].get(k, [0, 0, 0]) for m in MODES]
            ensure(
                len(a) == len(b) == 3
                and a[0] + a[2] == b[0] + b[2]
                and all(type(x) is int and x >= 0 for x in a + b)
            )
            for i, x in enumerate(a + b):
                groups[r["template"]][i] += x
    ensure(len(groups) == plan["evaluation_templates"])
    result = dict(documents=len(rows), templates=len(groups), unsupported=dict(unsupported))
    for mode in MODES:
        totals = defaultdict(lambda: [0, 0, 0])
        times = []
        additional = Counter()
        for r in rows:
            item = r[mode]
            ensure(
                set(item) == {"counts", "unscored", "elapsed_ns"}
                and type(item["elapsed_ns"]) is int
                and item["elapsed_ns"] > 0
            )
            times.append(item["elapsed_ns"])
            additional.update(item["unscored"])
            for label, count in item["counts"].items():
                for i, n in enumerate(count):
                    totals[label][i] += n
        times.sort()
        stats = rates(list(map(sum, zip(*totals.values()))))
        result[mode] = dict(
            strict=stats,
            per_label={k: rates(totals[k]) for k in labels},
            unscored=dict(additional),
            cpu_latency_ms={str(p): times[math.ceil(p * len(rows) / 100) - 1] / 1e6 for p in [50, 95]},
        )
    delta = result["candidate"]["strict"]["f1"] - result["baseline"]["strict"]["f1"]
    rng = random.Random(plan["bootstrap_seed"])
    samples = []
    for _ in range(plan["bootstrap_draws"]):
        values = rng.choices(list(groups.values()), k=len(groups))
        counts = list(map(sum, zip(*values)))
        samples.append(f1(*counts[3:]) - f1(*counts[:3]))
    samples.sort()
    result["paired_template_sensitivity"] = dict(
        delta=delta,
        p025=samples[math.ceil(0.025 * len(samples)) - 1],
        p975=samples[math.ceil(0.975 * len(samples)) - 1],
    )
    return result


def verify(out):
    plan = json.loads((out / "protocol.json").read_text())["plan"]
    historical = set(
        json.loads((ROOT / "artifacts/external-synthetic-v1-run1/protocol.json").read_text())[
            "sample_indices"
        ]
    )
    ensure(
        len(historical) == 500
        and len(plan["training_indices"]) == 639
        and len(plan["evaluation_indices"]) == 361
    )
    ensure(historical.union(plan["training_indices"], plan["evaluation_indices"]) == set(range(1500)))
    for k, d in plan["candidate_files"].items():
        ensure(hashlib.sha256((ROOT / k).read_bytes()).hexdigest() == d)
    for k, d in plan["tools"].items():
        ensure(hashlib.sha256((ROOT / "scripts" / k).read_bytes()).hexdigest() == d)
    rows = [json.loads(r) for r in (out / "documents.jsonl").read_text().splitlines()]
    result = report(rows, plan)
    ensure(result == json.loads((out / "results.json").read_text()))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=ROOT / "artifacts/template-comparison-v2")
    values = verify(parser.parse_args().path)
    print(values["documents"], "rows verified.", values["paired_template_sensitivity"])
