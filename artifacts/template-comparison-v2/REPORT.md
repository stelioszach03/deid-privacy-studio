# Can a small sequence model improve exact redaction proposals?

The updated detector matched **304 of 597** mapped annotations on 361 synthetic documents. The earlier detector matched 258 on exactly the same documents. Strict micro F1 increased by **8.55 percentage points**. The candidate still missed 293 annotations and proposed 243 unmatched spans. Every output needs human review.

| Exact span and mapped label | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Previous library](https://github.com/stelioszach03/deid-privacy-studio/tree/8bd1e331cb4e6d3ed30bd2bd1f9e561d60946441) | 258 | 302 | 339 | 46.07% | 43.22% | 44.60% |
| Updated library | 304 | 243 | 293 | 55.58% | 50.92% | 53.15% |

The [earlier 500-document evaluation](../external-synthetic-v1-run1/REPORT.md) used different rows and preceded a structured-overlap correction. Its 40.21% result remains historical. The paired baseline here includes that correction.

## Where the changes helped and hurt

| Category | Gold | Earlier TP / FP | New TP / FP | Earlier F1 | New F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Address | 141 | 0 / 9 | 33 / 58 | 0.00% | 28.45% |
| Credit card | 27 | 25 / 0 | 25 / 0 | 96.15% | 96.15% |
| Date | 41 | 36 / 50 | 36 / 13 | 56.69% | 80.00% |
| Email | 6 | 6 / 0 | 6 / 0 | 100% | 100% |
| Place | 84 | 25 / 34 | 20 / 24 | 34.97% | 31.25% |
| IBAN | 8 | 8 / 0 | 8 / 0 | 100% | 100% |
| IP | 0 | 0 / 0 | 0 / 0 | undefined | undefined |
| Organization | 73 | 31 / 86 | 29 / 51 | 32.63% | 37.91% |
| Person | 203 | 120 / 53 | 137 / 71 | 63.83% | 66.67% |
| Phone | 8 | 1 / 4 | 4 / 4 | 15.38% | 50.00% |
| SSN | 6 | 6 / 2 | 6 / 2 | 85.71% | 85.71% |
| ZIP | 0 | 0 / 64 | 0 / 20 | 0% | 0% |

The gain in address matches came with 49 more unmatched addresses. Place recall fell from 25/84 to 20/84. Person matches rose, with 18 more unmatched proposals. Only eight phone and six email annotations were present. No estimate of ZIP or IP recall is possible here.

## Study design

- **Data.** The [pinned Presidio Research fixture](https://github.com/data-privacy-stack/presidio-research/blob/6db3769a3388b4075b93ab2229c5e0b9c30137f7/data/synth_dataset_v2.json) has 1,500 synthetic records. Exclude the previous 500 by exact row index. Of the remaining 208 distinct template IDs, sort by SHA-256 of the UTF-8 string `deid-v2-template:` followed by the template ID. Use the first 138 templates (639 records) for development and fitting. Reserve the other 70 templates (361 records) for evaluation. The partitions share neither a template ID nor an identical full text. Related wording, shared fake identities, similarity to historical templates and contamination of pretrained spaCy remain possible. This is a within-corpus holdout.
- **Detector.** The [averaged structured perceptron](../../app/deid/context_tagger.py) decodes a 13-state BIO path for six entity types using token shapes, spacing, English NER tags and a fixed cue vocabulary. It has no general vocabulary of training strings. [Training](../../scripts/train_context.py) used ten shuffled passes with seed 173. The file stores 2,006 feature keys and a transition matrix. The updated pipeline also changes overlap resolution, date filtering, full-field recognition and handling of nested fragments. This comparison measures all changes together. It cannot isolate the learned model's contribution.
- **Scope.** The trained layer runs through `DeidEngine.deidentify` when the English model is available and text has at most 6,000 code points. The older helper `recognize` does not request the learned layer. Form rules match specific complete, colon-delimited lines such as Greek names, Spanish addresses and French phone fields. These are regression-tested examples. There is no multilingual free-text accuracy measurement.
- **Scoring.** The [frozen local plan](protocol.json) records both source trees, model weights, tools, mappings and indices before the paired run. Match exact Unicode code-point boundaries and mapped label. Partial matches get no credit. Of 652 gold annotations, 597 (91.56%) map to the 12 comparable categories. Excluded gold includes AGE 20, DOMAIN_NAME 5, NRP 18, TITLE 7 and US_DRIVER_LICENSE 5. Unscored model outputs are LOC 7, SIN_CA 2 and URL 5 for the baseline, SIN_CA 2 and URL 5 for the update. See [full counts](results.json). An unmatched prediction can reflect annotation scope or boundary disagreement. These numbers do not measure anonymity.
- **Sensitivity.** Resample 70 complete template groups with replacement in 5,000 paired draws, seed 20261214. Recompute pooled micro F1 for each detector before subtraction. The 2.5th and 97.5th percentiles of the difference are **+1.06 to +17.23 percentage points**. This describes template resampling within a convenience corpus. It excludes split choice, refitting, model-selection variation and population shift. Reuse of this holdout to select a subsequent model would compromise it.
- **Provenance.** The upstream repository is MIT licensed. Its data credits Fake Name Generator / Corban Works, LLC for synthetic identities under [CC BY-SA 3.0 US](https://creativecommons.org/licenses/by-sa/3.0/us/). No original records, raw values or matched text are distributed in the results. [Per-document evidence](documents.jsonl) contains indices, template IDs, counts and timings.

## Two different timing questions

**Library inference** took 2.08 / 4.20 ms (p50 / p95) for the baseline and 2.20 / 4.49 ms for the update on the held-out records. Both measured one detection and transformation per call. The candidate adds CPU work. The evaluator alternates the order by document and excludes model loading and warm-up.

**The review adapter** previously detected twice to attach inspection details. The new code returns detector names and replacements from one pass, then independently checks that replay reconstructs the output. Across 90 warmed calls per adapter, p50 / p95 fell from **13.57 / 14.72 ms** to **7.45 / 8.27 ms**. Each process warmed the three original synthetic examples once, then cycled through them 30 times under the configured policy with alternating adapter order. These are wall-clock durations around the full synchronous `_analyse` function on one arm64 Mac. They exclude HTTP, queueing and serialization. No public-server latency or throughput claim follows.

[Adapter measurements](adapter-timing.json) include individual durations and input and service hashes. To repeat in a checkout of [the portfolio](https://github.com/stelioszach03/stelioszach-portfolio), install its DeID adapter dependencies and English model, then run the following commands from that repository root.

```sh
base=$(mktemp -d)
git archive 1ffdb6433f3403c50b5e5dcbc7acc7e4a134c9c8 demo-services/deid | tar -x -C "$base"
python demo-services/tests/deid-adapter-timing.py "$base/demo-services/deid"
```

## Reproduce from this repository

Check the published aggregate arithmetic, paired resampling, partition counts and candidate source hashes with Python's standard library. The verifier checks internal consistency. To independently verify the corpus, baseline and model predictions, reproduce the full run below.

```sh
python3 -BS scripts/verify_context.py
```

Use a fresh Python 3.11 environment and a checkout with the baseline commit available. All outputs go to a new temporary directory. The scripts reject a changed source corpus. The frozen plan also records the exact English model file hashes. The script verifies that the plan stays fixed between freeze and evaluation.

```sh
tmp=$(mktemp -d)
python3.11 -m venv "$tmp/venv"
. "$tmp/venv/bin/activate"
python -m pip install -r requirements-external-eval.lock
curl -fL https://raw.githubusercontent.com/data-privacy-stack/presidio-research/6db3769a3388b4075b93ab2229c5e0b9c30137f7/data/synth_dataset_v2.json -o "$tmp/corpus.json"
mkdir "$tmp/old"
git archive 8bd1e331cb4e6d3ed30bd2bd1f9e561d60946441 app | tar -x -C "$tmp/old"
python scripts/train_context.py "$tmp/corpus.json" "$tmp/retrained.json"
cmp app/deid/context_weights.json "$tmp/retrained.json"
for action in freeze evaluate
do
    python scripts/compare_context.py "$action" --dataset "$tmp/corpus.json" --baseline "$tmp/old" --out "$tmp/run"
done
python -BS scripts/verify_context.py "$tmp/run"
```

Compare the new `strict`, `per_label` and `paired_template_sensitivity` fields with [results.json](results.json). Machine timings and timestamps will vary. The published model was retrained locally with byte-identical output before evaluating the reserved templates.
