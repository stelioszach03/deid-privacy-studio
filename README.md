# DeID Privacy Studio

**[Try text de-identification](https://stelioszach.com/demos/deid/)** · [Deployed adapter and UI source](https://github.com/stelioszach03/stelioszach-portfolio/tree/main/demo-services/deid)

The live workspace runs the bounded English-language CPU adapter, with fabricated examples and an inspectable review flow. This repository contains the broader library/API prototype; its database, file and worker features are not all exposed in the public demo. Use synthetic text only: missed identifiers and linkable pseudonyms remain possible.

A text-redaction prototype for exploring entity detection, overlap resolution and configurable privacy transformations on synthetic English-language examples.

[Project timeline](TIMELINE.md) · [Portfolio](https://stelioszach.com/projects/#deid)

## Measured external evaluation

A [fixed external synthetic evaluation](artifacts/external-synthetic-v1-run1/REPORT.md)
of the unchanged library on 500 records measured strict span-and-label micro
precision **39.29%**, recall **41.17%**, and F1 **40.21%**, with 90.57% of gold
entities covered by the declared label mapping. Full addresses and several phone
formats were weak. These limitations remain published; this is not clinical
validation, an anonymity guarantee or a benchmark of the separate live adapter.
The report also preserves local CPU timing, Unicode stress results and all
unsupported-category counts. No model was trained or tuned for this evaluation.

## Structured-span correction — October 9, 2026

A targeted overlap-resolution fix now keeps complete structured dates, street
addresses and postal codes ahead of conflicting statistical NER predictions.
Contextual identifier field labels (for example `SSN on file`) remain readable
when followed by a matching identifier. Acronyms used as names elsewhere are
not excluded. Seven deterministic regression tests cover these conflicts,
unchanged names, email priority and Unicode offsets:

```sh
python -m unittest discover -s tests -p test_structured_precedence.py -v
```

The 40.21% F1 above is the preserved historical **pre-fix library evaluation**.
This correction has not been evaluated on a new representative accuracy corpus;
it must not be described as a new overall F1 result or an anonymity guarantee.

## Inspect the live engineering work

The [review-workflow case study](https://github.com/stelioszach03/stelioszach-portfolio/blob/main/case-studies/deid-review.md) explains the problem, design decisions, a one-minute walkthrough and reproducible checks for the deployed adapter.

The adapter returns exact per-entity replacements so a reviewer can apply or keep a suggestion locally, add a missed span and undo a decision. Python codepoint offsets are preserved in the browser, including after emoji. Exported metadata distinguishes unreviewed suggestions from confirmed decisions; it never treats review as proof of anonymity. Those interface/adapter additions live in the linked portfolio repository, not this library's API contract.

For a short code review, start with [`DeidEngine.deidentify`](app/deid/engine.py), [overlap resolution](app/deid/recognizers.py) and [transformation helpers](app/deid/policies.py), then compare the smaller [deployed adapter](https://github.com/stelioszach03/stelioszach-portfolio/tree/main/demo-services/deid). The detector uses pretrained spaCy and hand-written patterns; no newly trained NER model or measured accuracy gain is claimed.

## Implementation

[The engine](app/deid/engine.py) supports 25 policy labels and three actions: width-preserving masking, salted SHA-256 pseudonyms and explicit redaction markers. [Recognizers](app/deid/recognizers.py) combine prioritized US/Canadian identifier patterns with an optional spaCy English NER model. Structured patterns take precedence when spans overlap.

Unknown policy actions are rejected by both the API schema and engine instead of silently returning the original value. Policy changes are in-memory and reset on restart. The API provides text/file processing, configuration and optional Celery jobs.

## Run locally

```bash
cp .env.example .env
# Set API_KEY and a fresh DEID_SALT in .env before exposing the API.
docker compose up -d --build
docker compose exec -T api alembic upgrade head
```

For a Python environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download en_core_web_sm
uvicorn app.main:app --reload
```

The default development URL is `http://localhost:8000`. When configured, `API_KEY` protects `/api/v1/*` except health; an empty key intentionally permits demo access. Never expose that default to sensitive data.

## Generate upload-size fixtures

The large synthetic upload files are generated locally and ignored by Git:

```bash
python3 tools/make_big_notes.py --output-dir /tmp/deid-size-fixtures
```

This writes `note_big_ok.txt` (950,000 bytes) and `note_big_fail.txt`
(1,200,000 bytes) with fabricated identifiers. They exercise size limits;
they are not representative accuracy-evaluation data.

## Verification and scope

Run `python -m pytest` for the repository suite. The regex/policy/API subset runs without model downloads; database/worker tests require their services, and NER behavior requires the spaCy model. The tests isolate rate-limit state so a deliberate 429 test does not affect later requests.

No representative per-label precision/recall evaluation is available. The committed 20-record synthetic generator fixture includes older Greek labels that do not match the current English-focused policy map. The engine falls back to regex-only detection when NER is unavailable; unrecognized names or identifier formats can remain in the output. Deterministic hashes remain linkable and are not anonymization.

This is not a clinical tool, a privacy guarantee, or evidence of HIPAA/GDPR/PIPEDA compliance. Use synthetic examples, not patient records or private financial data.

MIT licensed. See [LICENSE](LICENSE).
