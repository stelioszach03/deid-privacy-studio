"""Extract and review text from a trusted synthetic PDF on this machine only.

No web upload, PDF output, metadata sanitization or attempt to remove page images.
By default only counts, offsets, labels and detector names go to stdout.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pymupdf as pdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.deid.engine import DeidEngine  # noqa: E402
from app.deid.recognizers import _get_nlp  # noqa: E402

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 8
MAX_CHARS = 6000
DPI = 240
MAX_PIXELS = 12_000_000


def fixture(scan=True):
    """A native page followed by a raster-only copy, with fake metadata."""
    with pdf.open() as doc:
        doc.set_metadata({"title": "FIXTURE-METADATA"})
        page = doc.new_page(width=480, height=180)
        page.insert_text((30, 55), "Synthetic review", fontsize=22)
        page.insert_text((30, 105), "Email: demo@example.invalid", fontsize=22)
        if scan:
            pix = page.get_pixmap(dpi=DPI, colorspace=pdf.csGRAY, alpha=False)
            scanned = doc.new_page(width=480, height=180)
            scanned.insert_image(scanned.rect, stream=pix.tobytes("png"))
        return doc.tobytes(deflate=True)


def ocr(page, language):
    """Pipe raster bytes and text directly. Tesseract language data must already exist."""
    binary = shutil.which("tesseract")
    if not binary:
        raise ValueError("Tesseract is required for scanned pages")
    if not re.fullmatch(r"[a-z]{3}(?:\+[a-z]{3}){0,2}", language):
        raise ValueError("Choose one to three local OCR languages")
    w, h = [int(side * DPI / 72) + 1 for side in (page.rect.width, page.rect.height)]
    if min(w, h) < 2 or max(w, h) > 6000 or w * h > MAX_PIXELS:
        raise ValueError("Page too large for local OCR")
    image = page.get_pixmap(dpi=DPI, colorspace=pdf.csGRAY, alpha=False)
    try:
        process = subprocess.run(
            [binary, "stdin", "stdout", "-l", language, "--dpi", str(DPI)],
            input=image.tobytes("png"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError(
            "Local OCR failed or timed out. Check Tesseract and its language data."
        ) from None
    return process.stdout.decode("utf-8")


# OCR can insert a space around the at sign or the period before a suffix.
# Only rejoin a plausible address occupying an entire labelled field.
_EMAIL_FIELD = re.compile(
    r"^([ \t]*(?:e-?mail|courriel)[ \t]*:[ \t]*)"
    r"([\w.+%-]+[ \t]*@[ \t]*[\w-]+(?:[ \t]*\.[ \t]*[\w-]+)*[ \t]*\.[ \t]*[a-z]{2,24})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def normalize_ocr(text):
    def fix(match):
        return match[1] + re.sub(r"[ \t]+", "", match[2])

    return _EMAIL_FIELD.sub(fix, text)


def review(raw, mode="auto", language="eng", show_draft=False):
    if mode not in ("auto", "never", "always"):
        raise ValueError("Unknown OCR mode")
    if not raw.startswith(b"%PDF-") or len(raw) > MAX_BYTES:
        raise ValueError("Expected a PDF up to 10 MiB")
    engine = DeidEngine({}, "unused", "redact")
    result = {
        "source_pdf_modified": False,
        "scope": "Extracted text only. Check original pages, images, attachments and metadata separately.",
        "english_ner_active": _get_nlp("en") is not None,
        "pages": [],
    }
    with pdf.open(stream=raw, filetype="pdf") as doc:
        if not doc.is_pdf or doc.needs_pass or not 1 <= doc.page_count <= MAX_PAGES:
            raise ValueError("Expected an unlocked PDF of one to eight pages")
        for i, page in enumerate(doc, 1):
            text = "" if mode == "always" else page.get_text("text", sort=True)
            method = "text"
            if not text.strip():
                if mode == "never":
                    raise ValueError(f"Page {i} has no readable text and OCR disabled")
                text, method = ocr(page, language), "ocr"
            if not text.strip() or len(text) > MAX_CHARS:
                raise ValueError(
                    f"Page {i} needs manual review. Empty extraction or over 6000 characters."
                )
            extracted = text
            if method == "ocr":
                text = normalize_ocr(text)
            prediction = engine.deidentify(text, review=True)
            entry = {
                "page": i,
                "method": method,
                "characters": len(text),
                "ocr_spacing_normalized": text != extracted,
                "offsets": "page text after normalization, Unicode code points, exclusive end",
                "images_with_text_layer": method == "text" and bool(page.get_image_info()),
                "review_required": True,
                "detections": [
                    {k: e[k] for k in ["label", "detector", "span"]} for e in prediction["entities"]
                ],
            }
            if show_draft:
                entry["draft"] = prediction["result_text"]
            result["pages"].append(entry)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument(
        "--example", action="store_true", help="Generate a two-page fictional PDF in memory"
    )
    inputs.add_argument("--pdf", type=Path, help="Local trusted synthetic PDF")
    parser.add_argument("--ocr", choices=["auto", "never", "always"], default="auto")
    parser.add_argument(
        "--lang", default="eng", help="Locally installed Tesseract languages, e.g. eng+ell"
    )
    parser.add_argument(
        "--show-draft", action="store_true", help="Print transformed text. Misses may be visible."
    )
    args = parser.parse_args()
    try:
        if args.example:
            raw = fixture()
        else:
            if not args.pdf.is_file():
                raise ValueError("Expected a local PDF file")
            with args.pdf.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        output = review(raw, args.ocr, args.lang, args.show_draft)
    except (OSError, RuntimeError, ValueError, pdf.FileDataError):
        parser.exit(2, "Review failed. Check PDF, file limits, OCR availability and language files.\n")
    print(json.dumps(output, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
