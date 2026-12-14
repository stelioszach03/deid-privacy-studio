"""Create fictional PDFs entirely in memory. Install the optional PDF dependencies."""

import json
import shutil

import pytest

pdf = pytest.importorskip("pymupdf")
from scripts import review_pdf as tool  # noqa: E402


def test_text_only_no_ocr_and_no_matched_values(monkeypatch):
    def forbidden(*_):
        raise AssertionError("OCR used for a text-layer PDF")

    monkeypatch.setattr(tool, "ocr", forbidden)
    result = tool.review(tool.fixture(scan=False))
    assert result["source_pdf_modified"] is False
    page = result["pages"][0]
    assert page["method"] == "text"
    assert "EMAIL" in [d["label"] for d in page["detections"]]
    assert "draft" not in page
    assert "example.invalid" not in json.dumps(result)
    assert "FIXTURE-METADATA" not in json.dumps(result)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Local Tesseract not installed")
def test_two_pages_actual_ocr():
    result = tool.review(tool.fixture(), show_draft=True)
    assert [p["method"] for p in result["pages"]] == ["text", "ocr"]
    for page in result["pages"]:
        assert "[REDACTED:EMAIL]" in page["draft"]
        assert "demo@example.invalid" not in page["draft"]
        assert page["review_required"]


def test_no_invisible_skip_when_ocr_disabled():
    with pytest.raises(ValueError, match="OCR disabled"):
        tool.review(tool.fixture(), mode="never")


def test_mixed_page_warns_about_images():
    with pdf.open(stream=tool.fixture(), filetype="pdf") as doc:
        doc[1].insert_text((10, 10), "Caption")
        result = tool.review(doc.tobytes(), mode="never")
    assert result["pages"][1]["images_with_text_layer"]


def test_refuse_unbounded_or_empty_inputs(monkeypatch):
    with pytest.raises(ValueError):
        tool.review(b"")
    monkeypatch.setattr(tool, "MAX_BYTES", 20)
    with pytest.raises(ValueError):
        tool.review(tool.fixture(scan=False))
    monkeypatch.setattr(tool, "MAX_BYTES", 10000000)
    monkeypatch.setattr(tool, "MAX_PAGES", 1)
    with pytest.raises(ValueError):
        tool.review(tool.fixture())


def test_tesseract_failure_does_not_echo_data(monkeypatch):
    monkeypatch.setattr(tool.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="Tesseract"):
        tool.review(tool.fixture())


def test_only_rejoin_complete_email_fields():
    assert tool.normalize_ocr("Email: demo @example. invalid") == "Email: demo@example.invalid"
    prose = "Please email: demo@example. invalid now\nNote: x.y"
    assert tool.normalize_ocr(prose) == prose
