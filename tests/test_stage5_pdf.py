"""Stage 5: PDF identification, embedded ZUGFeRD/Factur-X XML, digital PDF text extraction, unsafe PDFs."""

from __future__ import annotations

import io
from decimal import Decimal

import pytest

from tests.stage5_support import SAMPLES, doc_dict, expectation, field_mismatches, process_sample, processor
from transmutiq.document_intelligence.document_detector import sniff_bytes
from transmutiq.document_intelligence.models import (
    DocumentFormat,
    ExtractionMethod,
    FieldStatus,
    ProcessingStatus,
    Severity,
)
from transmutiq.document_intelligence.pdf_parser import security_flags
from transmutiq.document_intelligence.samples import make_facturx, render_cii, render_pdf


@pytest.mark.parametrize("file", ["zugferd_en16931_de.pdf", "zugferd_basic_en.pdf"])
def test_factur_x_embedded_xml_is_extracted_directly(file: str) -> None:
    doc = process_sample(file)
    exp = expectation(file)["expected"]
    m = doc.metadata
    assert m.detected_format is DocumentFormat.ZUGFERD_FACTURX_PDF
    assert m.extraction_method is ExtractionMethod.EMBEDDED_XML and m.profile == exp["profile"]
    assert m.schema_validation.startswith("valid: Factur-X 1.0")
    assert [a.filename for a in m.embedded_attachments if a.selected] == ["factur-x.xml"]
    assert field_mismatches(doc, exp) == []
    assert doc.invoice.gross_amount.method is ExtractionMethod.EMBEDDED_XML
    assert doc.invoice.gross_amount.evidence[0].location.startswith("factur-x.xml:/rsm:CrossIndustryInvoice/")
    assert any("confirmed by pdf_text" in n for n in doc.invoice.gross_amount.notes)  # text layer cross-check agrees
    assert doc.discrepancies == [] and m.processing_status is ProcessingStatus.COMPLETED
    assert len(doc.line_items) == exp["line_count"]


def test_text_and_embedded_xml_disagreement_preserves_both_values() -> None:
    file = "zugferd_text_xml_discrepancy.pdf"
    exp = expectation(file)["expected"]
    doc = process_sample(file)
    gross = doc.invoice.gross_amount
    assert gross.value == str(Decimal(exp["invoice.gross_amount"]))  # structured value is reported ...
    assert gross.status is FieldStatus.CONFLICTING  # ... but never silently: the field is flagged
    assert [(a.method, a.value) for a in gross.alternatives] == [(ExtractionMethod.PDF_TEXT, exp["visible_gross_amount"])]
    [disc] = doc.discrepancies
    assert disc.field == "invoice.gross_amount" and disc.severity is Severity.WARNING
    assert (disc.primary_value, disc.other_value) == (gross.value, exp["visible_gross_amount"])
    assert "both values preserved" in disc.resolution
    assert doc.metadata.processing_status is ProcessingStatus.COMPLETED_WITH_WARNINGS
    assert gross.confidence < 0.7


def test_multiple_embedded_invoice_xml_files() -> None:
    doc = process_sample("edge_cases/zugferd_multiple_xml.pdf")
    atts = {a.filename: a for a in doc.metadata.embedded_attachments}
    assert set(atts) == {"factur-x.xml", "invoice_copy.xml", "lieferschein.csv"}
    assert atts["factur-x.xml"].selected and atts["invoice_copy.xml"].is_invoice_xml and not atts["invoice_copy.xml"].selected
    assert not atts["lieferschein.csv"].is_invoice_xml
    assert any("2 embedded invoice XML files" in m for m in doc.metadata.messages)
    assert not doc.invoice.invoice_number.value.endswith("-ALT")


def test_pdf_with_attachments_but_no_invoice_xml_falls_back_to_text() -> None:
    doc = process_sample("edge_cases/pdf_without_invoice_xml.pdf")
    assert doc.metadata.detected_format is DocumentFormat.DIGITAL_PDF
    assert doc.metadata.extraction_method is ExtractionMethod.PDF_TEXT
    assert any("no embedded invoice XML" in m for m in doc.metadata.messages)
    assert field_mismatches(doc, expectation("edge_cases/pdf_without_invoice_xml.pdf")["expected"]) == []


@pytest.mark.parametrize("file", ["digital_de_classic.pdf", "digital_en_modern.pdf", "digital_de_multivat.pdf"])
def test_digital_pdf_layouts(file: str) -> None:
    exp = expectation(file)["expected"]
    doc = process_sample(file)
    assert doc.metadata.detected_format is DocumentFormat.DIGITAL_PDF
    assert doc.metadata.extraction_method is ExtractionMethod.PDF_TEXT
    assert field_mismatches(doc, exp) == []
    assert len(doc.line_items) == exp["line_count"]
    assert sorted(str(t.rate) for t in doc.tax_breakdown) == sorted(exp["vat_rates"])
    assert doc.metadata.processing_status is ProcessingStatus.COMPLETED
    # provenance: page, bounding box and the line text for labelled fields
    ev = doc.invoice.invoice_number.evidence[0]
    assert ev.page == 1 and ev.bbox is not None and doc.invoice.invoice_number.value in ev.snippet
    # heuristically found names are inferred, never shown as certain
    assert doc.supplier.name.status is FieldStatus.INFERRED and doc.supplier.name.confidence <= 0.7


def test_multivat_pdf_breakdown_and_header_rate() -> None:
    doc = process_sample("digital_de_multivat.pdf")
    assert [(t.rate, t.taxable_amount is not None) for t in doc.tax_breakdown] == [(Decimal("19"), True),
                                                                                  (Decimal("7"), True)]
    assert doc.invoice.vat_rate.value is None and "several VAT rates" in doc.invoice.vat_rate.notes[0]
    assert sum(t.tax_amount for t in doc.tax_breakdown) == doc.invoice.vat_amount.as_decimal()
    assert {ln.vat_rate for ln in doc.line_items} == {Decimal("7"), Decimal("19")}


def test_unsafe_or_unreadable_pdfs_are_rejected() -> None:
    for file, text in (("edge_cases/empty_invoice.pdf", "empty file"),
                       ("edge_cases/corrupt_invoice.pdf", "corrupt or unreadable PDF"),
                       ("edge_cases/encrypted_with_password.pdf", "requires a password")):
        doc = process_sample(file)
        assert doc.metadata.processing_status is ProcessingStatus.REJECTED, file
        assert any(text in m for m in doc.metadata.messages), (file, doc.metadata.messages)
        assert all(fv.value is None for _, fv in doc.header_fields())


def test_pdf_encrypted_with_empty_user_password_is_opened_read_only() -> None:
    doc = process_sample("edge_cases/encrypted_empty_user_password.pdf")
    assert doc.metadata.processing_status is ProcessingStatus.COMPLETED
    assert any("empty user password" in m for m in doc.metadata.messages)


def test_content_wins_over_extension() -> None:
    doc = process_sample("edge_cases/xrechnung_saved_as.pdf")
    assert doc.metadata.detected_format is DocumentFormat.XRECHNUNG_UBL
    assert any("does not match the content" in m for m in doc.metadata.messages)
    pdf_as_xml = processor().process_bytes((SAMPLES / "digital_de_classic.pdf").read_bytes(), "renamed.xml")
    assert pdf_as_xml.metadata.detected_format is DocumentFormat.DIGITAL_PDF


@pytest.mark.parametrize("data,kind", [(b"%PDF-1.7\n", "pdf"), (b"\x89PNG\r\n\x1a\nxx", "image"), (b"\xff\xd8\xffxx", "image"),
                                       (b"PK\x03\x04xx", "zip"), (b"<?xml version='1.0'?><a/>", "xml"),
                                       (b"hello", "text"), (b"\x00\x9f\x92\x96" * 3, "unknown"), (b"", "empty")])
def test_signature_sniffing(data: bytes, kind: str) -> None:
    assert sniff_bytes(data).kind == kind


def test_unsupported_formats() -> None:
    for file in ("edge_cases/invoice_archive.zip", "edge_cases/invoice_notes.txt", "edge_cases/not_an_invoice.xml"):
        doc = process_sample(file)
        assert doc.metadata.processing_status is ProcessingStatus.UNSUPPORTED, file


def test_active_pdf_content_is_flagged_never_executed() -> None:
    pdf = render_pdf(doc_dict(), "de_classic")
    assert security_flags(pdf) == []
    tampered = pdf.replace(b"/Type /Catalog", b"/Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >>", 1)
    assert set(security_flags(tampered)) >= {"javascript", "open_action"}
    doc = processor().process_bytes(tampered, "js.pdf")
    assert "javascript" in doc.metadata.security_flags
    assert any("never executed" in m for m in doc.metadata.messages)


def test_oversized_file_is_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "big.pdf"
    path.write_bytes((SAMPLES / "digital_de_classic.pdf").read_bytes())
    doc = processor(max_file_bytes=1000).process_file(path)
    assert doc.metadata.processing_status is ProcessingStatus.REJECTED
    assert "larger than the limit" in doc.metadata.messages[0]


def test_generated_factur_x_round_trip_with_profile_from_xml() -> None:
    pdf = make_facturx(render_pdf(doc_dict(), "de_classic"), render_cii(doc_dict(), "basic"), "basic")
    doc = processor().process_bytes(pdf, "fx.pdf")
    assert doc.metadata.profile == "Factur-X/ZUGFeRD BASIC" and doc.invoice.gross_amount.value == "177.67"
    assert any("XMP metadata declares conformance level BASIC" in m for m in doc.metadata.messages)
    assert io.BytesIO(pdf).getbuffer().nbytes < 50_000
