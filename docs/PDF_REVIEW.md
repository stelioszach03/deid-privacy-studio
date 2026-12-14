# Review text from a synthetic PDF locally

The [command-line tool](../scripts/review_pdf.py) generates a two-page synthetic example in memory or reads a trusted local PDF. The default JSON provides page numbers, extraction method, detector names, labels, span offsets and warnings. The example needs no external file or network after installation.

**The original PDF remains untouched.** No output PDF is created. Images, underlying text, metadata, attachments and annotations may still contain identifiers. Use only trusted, invented examples. This script offers no sandbox for untrusted documents.

## Try the two-page example

Install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) with the English language data. In a Python 3.11 virtual environment at the repository root, run the following.

```sh
python -m pip install -r requirements-external-eval.lock -r requirements-pdf.txt
tesseract --list-langs
python scripts/review_pdf.py --example
python scripts/review_pdf.py --example --show-draft
```

The program renders a fictional contact line on page one, then inserts only its pixels on page two. A test with PyMuPDF 1.28.2 and Tesseract 5.5.2 produced the following results.

| Page | Method | Character count | Detected label | Span | OCR spacing adjusted |
| --- | --- | ---: | --- | --- | --- |
| 1 | text layer | 45 | EMAIL | [25, 45) | no |
| 2 | local OCR | 46 | EMAIL | [25, 45) | yes |

The first OCR pass inserted a space before the email suffix, causing a missed detection. A small normalization rule now joins spaces only around punctuation within complete email fields labelled Email, E-mail or Courriel. The example was used to develop this rule. It is a regression fixture, with no independent estimate of OCR accuracy. Results vary with language data, fonts, image quality and layout.

## Review another fictional fixture

```sh
python scripts/review_pdf.py --pdf synthetic.pdf
python scripts/review_pdf.py --pdf synthetic.pdf --ocr always --lang eng
python scripts/review_pdf.py --pdf synthetic.pdf --ocr never
```

- Default `--ocr auto` uses embedded text if present. A page with a tiny caption and an image can therefore lose most of its content. Check `images_with_text_layer` and compare with `--ocr always` for mixed pages. An image flag alone cannot identify all hidden content.
- `--ocr always` rasterizes every page to grayscale at 240 dpi and pipes it to [Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html). `--ocr never` stops on an empty text layer. OCR language options such as `eng+ell` require installed models. Additional OCR languages do not change the English NER model.
- Offsets use Unicode code points in the extracted page text after optional normalization, with an exclusive end. They do not locate pixels or PDF objects. Every page is marked for review, even if nothing was detected.
- Bounds are 10 MiB per input, eight pages, 6,000 extracted code points per page, 12 million rendered pixels, a 6,000-pixel side and a 20-second OCR timeout per page. The program rejects empty extractions, encrypted inputs requiring a password and oversized requests. Complex documents can still consume resources.
- The default invocation omits the extracted text and transformed draft. `--show-draft` prints the transformed text to stdout. Unmatched identifiers can appear there or in terminal logs. The local CLI does not send PDF content to the website.
- PyMuPDF and Tesseract are optional third-party components installed separately. Review [PyMuPDF licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) and [Tesseract licensing](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE) before redistribution.

To run the [PDF regression tests](../tests/test_pdf_review.py), install the repository's regular test dependencies as well. The OCR test requires Tesseract with English data. Tests that need PyMuPDF skip when that optional dependency is absent.

```sh
python -m pip install -r requirements.txt
python -m pytest tests/test_pdf_review.py
```
