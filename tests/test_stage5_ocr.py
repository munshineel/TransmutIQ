"""Stage 5: optional Tesseract OCR - availability, graceful fallback and (when installed) real OCR."""

from __future__ import annotations

import pytest

from tests.stage5_support import NO_OCR, OCR, SAMPLES, expectation, field_mismatches, process_sample, processor
from transmutiq.document_intelligence import ocr as ocr_module
from transmutiq.document_intelligence.models import DocumentFormat, ExtractionMethod, ProcessingStatus
from transmutiq.document_intelligence.ocr import INSTALL_INSTRUCTIONS, _parse_tsv, check_availability, find_tesseract

needs_tesseract = pytest.mark.skipif(not OCR.available, reason=f"Tesseract not available: {OCR.message[:80]}")


def test_missing_tesseract_is_reported_with_instructions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr_module.shutil, "which", lambda *_a, **_k: None)
    monkeypatch.setattr(ocr_module, "WINDOWS_DEFAULT_PATHS", ())
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    assert find_tesseract() is None
    avail = check_availability()
    assert not avail.available and "not found" in avail.message
    assert "UB-Mannheim" in avail.message and "tesseract-ocr-deu" in avail.message
    assert "UB-Mannheim" in INSTALL_INSTRUCTIONS


def test_missing_language_pack_is_reported() -> None:
    if not OCR.available:
        pytest.skip("Tesseract not installed")
    avail = check_availability("deu+xyz")
    assert not avail.available and avail.missing_languages == ["xyz"]


@pytest.mark.parametrize("file", ["scanned_de.pdf", "scanned_en.pdf"])
def test_scanned_pdf_without_ocr_returns_no_fabricated_values(file: str) -> None:
    doc = process_sample(file, ocr=NO_OCR)
    m = doc.metadata
    assert m.detected_format is DocumentFormat.SCANNED_PDF
    assert m.processing_status is ProcessingStatus.OCR_UNAVAILABLE and m.extraction_method is ExtractionMethod.NONE
    assert all(fv.value is None for _, fv in doc.header_fields()) and doc.line_items == []
    assert doc.ocr.available is False and doc.ocr.attempted is False
    assert any("not extracted" in msg for msg in m.messages)
    assert doc.confidence is None


def test_ocr_off_mode_and_other_formats_keep_working_without_ocr() -> None:
    p = processor(ocr=NO_OCR, ocr_mode="off")
    scanned = p.process_file(SAMPLES / "scanned_de.pdf")
    assert "disabled by configuration" in scanned.ocr.message
    for file in ("xrechnung_ubl_de.xml", "zugferd_en16931_de.pdf", "digital_de_classic.pdf"):
        doc = p.process_file(SAMPLES / file)
        assert doc.metadata.processing_status is ProcessingStatus.COMPLETED, file


def test_tsv_parsing_groups_words_into_lines_with_confidence() -> None:
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t10\t10\t50\t12\t96.5\tRechnung",
        "5\t1\t1\t1\t1\t2\t70\t10\t20\t12\t40.0\tNr.",
        "5\t1\t1\t1\t2\t1\t10\t30\t40\t12\t90.0\t100186",
        "5\t1\t1\t1\t2\t2\t60\t30\t40\t12\t-1\t ",
    ])
    lines, confs, low = _parse_tsv(tsv, page_no=1, low_threshold=60)
    assert [ln.text for ln in lines] == ["Rechnung Nr.", "100186"]
    assert lines[0].confidence == pytest.approx(68.25) and lines[0].bbox == (10.0, 10.0, 90.0, 22.0)
    assert confs == [96.5, 40.0, 90.0] and low == 1


@needs_tesseract
@pytest.mark.parametrize("file", ["scanned_de.pdf", "scanned_en.pdf"])
def test_real_ocr_on_scanned_samples(file: str) -> None:
    doc = process_sample(file, ocr=OCR)
    exp = expectation(file)["expected"]
    assert doc.metadata.extraction_method is ExtractionMethod.OCR
    assert doc.ocr.attempted and doc.ocr.mean_word_confidence > 70 and doc.ocr.words > 50
    # supplier names are compared separately: OCR may confuse 'o' and '0' in legal forms such as 'Sp. z o.o.'
    assert field_mismatches(doc, exp, skip=("supplier.name",)) == []
    assert doc.invoice.gross_amount.evidence[0].ocr_confidence is not None
    assert doc.invoice.gross_amount.confidence <= 0.85  # OCR values are capped below text-layer values
    assert len(doc.line_items) == exp["line_count"]
