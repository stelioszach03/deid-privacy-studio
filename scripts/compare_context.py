"""Freeze and run a paired comparison on held-out synthetic templates. CPU only."""

from collections import Counter
from datetime import datetime, timezone
import argparse
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import platform
import sys
from time import perf_counter_ns

from evaluate_external import DATA_SHA, GOLD_MAP, PRED_MAP, REVISION, load_dataset, digest, file_sha
from train_context import ROOT, partitions
from verify_context import report

BASE_COMMIT = "8bd1e331cb4e6d3ed30bd2bd1f9e561d60946441"


def files(root):
    return {
        str(p.relative_to(root)): file_sha(p)
        for p in sorted((root / "app/deid").glob("*"))
        if p.suffix in (".py", ".json")
    }


def protocol(data, baseline):
    training, evaluation = partitions(data)
    model = Path(importlib.util.find_spec("en_core_web_sm").origin).parent
    sources = [
        Path(__file__),
        ROOT / "scripts/train_context.py",
        ROOT / "scripts/evaluate_external.py",
        ROOT / "scripts/verify_context.py",
    ]
    return dict(
        schema="template-comparison-v2",
        corpus_sha256=DATA_SHA,
        corpus_revision=REVISION,
        baseline_commit=BASE_COMMIT,
        baseline_files=files(baseline),
        candidate_files=files(ROOT),
        tools={f.name: file_sha(f) for f in sources},
        training_indices=training,
        evaluation_indices=evaluation,
        training_templates=len({data[i]["template_id"] for i in training}),
        evaluation_templates=len({data[i]["template_id"] for i in evaluation}),
        gold_map=GOLD_MAP,
        prediction_map=PRED_MAP,
        record_fingerprint=digest([data[i] for i in evaluation]),
        spacy=importlib.metadata.version("spacy"),
        model=importlib.metadata.version("en-core-web-sm"),
        model_sha256={
            str(f.relative_to(model)): file_sha(f)
            for f in sorted(model.rglob("*"))
            if f.is_file() and "__pycache__" not in f.parts
        },
        bootstrap_seed=20261214,
        bootstrap_draws=5000,
    )


def engines(baseline):
    import app.deid.engine as candidate
    from app.deid import recognizers

    # Import a separately checked out baseline package in the same interpreter.
    # Both versions share the unchanged settings class and default policies.
    prefix = "_comparison_control"
    src = baseline / "app/deid"
    spec = importlib.util.spec_from_file_location(
        prefix, src / "__init__.py", submodule_search_locations=[str(src)]
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules[prefix] = package
    spec.loader.exec_module(package)
    control = importlib.import_module(prefix + ".engine")
    old = importlib.import_module(prefix + ".recognizers")
    if candidate.POLICY_MAP != control.POLICY_MAP or any(
        x._get_nlp("en") is None for x in (old, recognizers)
    ):
        raise RuntimeError("Policy drift or missing recognizer")
    return {
        k: lib.DeidEngine(lib.POLICY_MAP, "synthetic-only", "mask")
        for k, lib in [("baseline", control), ("candidate", candidate)]
    }


def counts(record, engine):
    start = perf_counter_ns()
    result = engine.deidentify(record["full_text"])
    duration = perf_counter_ns() - start
    predicted = {(*e["span"], PRED_MAP[e["label"]]) for e in result["entities"] if e["label"] in PRED_MAP}
    gold = {
        (e["start_position"], e["end_position"], GOLD_MAP[e["entity_type"]])
        for e in record["spans"]
        if e["entity_type"] in GOLD_MAP
    }
    labels = sorted({e[2] for e in gold | predicted})
    classified = [
        Counter(k for _, _, k in part) for part in (gold & predicted, predicted - gold, gold - predicted)
    ]
    return dict(
        elapsed_ns=duration,
        counts={label: [c[label] for c in classified] for label in labels},
        unscored=dict(Counter(e["label"] for e in result["entities"] if e["label"] not in PRED_MAP)),
    )


def write(path, data):
    with path.open("x") as fp:
        json.dump(data, fp, sort_keys=True, indent=2, allow_nan=False)
        fp.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "evaluate"])
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    data = load_dataset(args.dataset)
    plan = protocol(data, args.baseline)
    if (plan["spacy"], plan["model"]) != ("3.8.7", "3.8.0"):
        raise RuntimeError("Use pinned English NER")
    frozen = args.out / "protocol.json"
    if args.action == "freeze":
        args.out.mkdir(parents=True, exist_ok=False)
        write(frozen, dict(created_utc=datetime.now(timezone.utc).isoformat(), plan=plan))
        print("Frozen", file_sha(frozen))
        return
    if not json.loads(frozen.read_text())["plan"] == plan:
        raise ValueError("Protocol changed")
    started = datetime.now(timezone.utc).isoformat()
    models = engines(args.baseline)
    for engine in models.values():
        engine.deidentify("Demo contact demo@example.invalid.")
    idx = plan["evaluation_indices"]
    rows = []
    with (args.out / "documents.jsonl").open("x") as handle:
        for position, i in enumerate(idx):
            record = data[i]
            row = dict(
                index=i,
                template=record["template_id"],
                unsupported=dict(
                    Counter(s["entity_type"] for s in record["spans"] if s["entity_type"] not in GOLD_MAP)
                ),
            )
            for mode in list(models) if not position % 2 else list(models)[::-1]:
                row[mode] = counts(record, models[mode])
            rows.append(row)
            handle.write(json.dumps(row, separators=(",", ":"), sort_keys=True, allow_nan=False) + "\n")
    write(
        args.out / "runtime.json",
        dict(
            started_utc=started,
            finished_utc=datetime.now(timezone.utc).isoformat(),
            platform=platform.system(),
            machine=platform.machine(),
            python=platform.python_version(),
            numpy=importlib.metadata.version("numpy"),
            spacy=plan["spacy"],
            model=plan["model"],
        ),
    )
    results = report(rows, plan)
    write(args.out / "results.json", results)
    print(
        results["baseline"]["strict"], results["candidate"]["strict"], results["paired_template_sensitivity"]
    )


if __name__ == "__main__":
    main()
