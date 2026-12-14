# Does a small Transformer improve span proposals on this development split?

Adding one Transformer encoder layer **reduced mean exact F1 from 41.04% to 33.42%** over three paired training seeds. The simpler token classifier had higher precision and recall in every pair. This exploratory result gives no reason to add the tested encoder to the demo.

## Matched comparison

Both classifiers start from the same token shapes, local English NER tags, spacing and fixed cue features used by the [development pipeline](../../scripts/train_context.py). The feature vocabulary has 2,036 entries learned from the internal training rows. Unseen keys contribute zero. A token representation sums 32-dimensional feature embeddings, divides by the square root of the number of active features and adds a fixed sinusoidal position vector.

- **Linear head** applies a learned affine map to 13 BIO states. Embeddings are learned too. The model has 65,613 parameters and already receives hand-designed contextual features.
- **Encoder + head** inserts one [PyTorch TransformerEncoderLayer](https://docs.pytorch.org/docs/2.8/generated/torch.nn.TransformerEncoderLayer.html) with four attention heads, width 32, feed-forward width 64, pre-normalization, ReLU, 0.1 dropout and a padding mask. It has 74,157 parameters. This comparison changes the entire encoder block, including its feed-forward path and normalization. It cannot isolate the causal effect of self-attention.

Both models train from scratch on the same minibatch order for each seed with matched initial embedding and output weights. The settings are 12 epochs, batch 16, AdamW with learning rate 0.003 and weight decay 0.01, inverse-square-root class frequencies and token cross-entropy excluding padding. Decoding enforces legal BIO transitions by Viterbi with zero learned transition scores. All six fits finish before internal evaluation features are extracted. No trained comparator or detector weights are published here.

## Internal split and scoring

The [study script](../../scripts/attention_study.py) checks the corpus hash and the SHA-256 digest of the earlier study's 639 development indices. Only those records enter the experiment. The historical 500 and frozen 361 are excluded from fitting, evaluation and model selection.

Order the 138 development template IDs by SHA-256 of the UTF-8 string `deid-development-attention-v1:` followed by the ID. Fit on the first 92 templates (414 documents) and compare on the remaining 46 (225 documents). The halves share no template ID or identical full text. The earlier feature design and deployed tagger already used this development pool. This split is exploratory and cannot serve as independent validation of that earlier work.

Score 371 annotations across ADDRESS, DATE, GPE, ORG, PERSON and PHONE. Exact Unicode code-point boundaries and the mapped type must both match. There is no regex merger, field override, production tagger prediction or output filter. The [separate full-system experiment](../template-comparison-v2/REPORT.md) uses different documents, 12 categories and additional detector layers. Its F1 cannot be ranked against the values here.

| Seed | Model | TP | FP | FN | Precision | Recall | F1 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 173 | Linear head | 180 | 291 | 191 | 38.22% | 48.52% | 42.76% |
| 173 | Encoder + head | 170 | 334 | 201 | 33.73% | 45.82% | 38.86% |
| 174 | Linear head | 173 | 314 | 198 | 35.52% | 46.63% | 40.33% |
| 174 | Encoder + head | 119 | 293 | 252 | 28.88% | 32.08% | 30.40% |
| 175 | Linear head | 164 | 284 | 207 | 36.61% | 44.20% | 40.05% |
| 175 | Encoder + head | 137 | 376 | 234 | 26.71% | 36.93% | 31.00% |

The paired difference in mean F1 was **−7.63 percentage points** before rounding. As a post-hoc sensitivity check, draw 46 whole template groups with replacement, using the same draw for all six runs. Recompute pooled F1 per run, average across the three seeds within each architecture, then subtract. Across 5,000 draws with seed 7392, the 2.5th and 97.5th percentiles were **−12.71 to −1.66 points**. This describes the sampled templates with the fitted models held fixed. Three seeds and one split say little about other training regimes, pretrained Transformers, larger corpora or privacy outcomes.

## Verify and reproduce

The [published numeric artifact](results.json) stores counts in development-index order as triples of true positives, false positives and false negatives. It also includes template IDs, package versions, model sizes, training durations and script and dataset hashes. No corpus text, token IDs, span values or predictions are included. The verifier checks split membership, the script hash, paired gold counts, saved metrics and the sensitivity calculation using Python's standard library.

```sh
python3 -BS scripts/verify_attention.py
```

For a full CPU run, use the original [pinned synthetic fixture](https://github.com/data-privacy-stack/presidio-research/blob/6db3769a3388b4075b93ab2229c5e0b9c30137f7/data/synth_dataset_v2.json) locally and follow the [source attribution and download instructions](../template-comparison-v2/REPORT.md#reproduce-from-this-repository). Start from the repository root with a fresh Python 3.11 environment. The input file is assumed to be at `$tmp/corpus.json`. The output location must be new.

```sh
python -m pip install -r requirements-external-eval.lock
python -m pip install torch==2.8.0
python scripts/attention_study.py "$tmp/corpus.json" "$tmp/attention.json"
```

The recorded run used Python 3.11.15, PyTorch 2.8.0, spaCy 3.8.7, English model 3.8.0 and NumPy 2.4.6 on an arm64 Mac, with one CPU thread. Repeating all six fits on the same machine reproduced every document's counts. Training durations include setup, with a substantial cold-start cost for the first run. Different numerical environments can yield different fits. [Regression tests](../../tests/test_attention_study.py) check the offline evidence and, when PyTorch is installed, paired initialization, attention masking, Unicode decoding and split integrity.
