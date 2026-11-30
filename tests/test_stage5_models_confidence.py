"""Stage 5: Pydantic extraction schema and the rule-based confidence model."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from tests.stage5_support import doc_dict, processor
from transmutiq.data_generation.stage1.documents import render_ubl
from transmutiq.document_intelligence.confidence import adjust_field
from transmutiq.document_intelligence.models import (
    DocumentFormat,
    DocumentMetadata,
    Evidence,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
    FieldValue,
    LineItem,
    ValidationStatus,
)


def test_field_value_types_are_validated() -> None:
    with pytest.raises(ValidationError):
        FieldValue(name="net_amount", value_type="decimal", value="12,50")
    with pytest.raises(ValidationError):
        FieldValue(name="net_amount", value_type="decimal", value="NaN")
    with pytest.raises(ValidationError):
        FieldValue(name="invoice_date", value_type="date", value="2026-02-30")
    fv = FieldValue(name="invoice_date", value_type="date")
    with pytest.raises(ValidationError):
        fv.value = "31.01.2026"  # assignment is validated too
    assert FieldValue(name="x", value="  ").value is None
    with pytest.raises(ValidationError):
        FieldValue(name="x", confidence=1.5)
    with pytest.raises(ValidationError):
        FieldValue(name="x", unknown="y")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Evidence(source=ExtractionMethod.OCR, ocr_confidence=101)


def test_decimal_values_never_pass_through_float() -> None:
    fv = FieldValue(name="gross_amount", value_type="decimal", value="0.30")
    assert fv.as_decimal() == Decimal("0.1") + Decimal("0.2")
    line = LineItem(net_amount="0.10", unit_price="0.1000")  # type: ignore[arg-type]
    assert isinstance(line.net_amount, Decimal) and line.unit_price == Decimal("0.1000")


def test_document_json_round_trip() -> None:
    doc = processor().process_bytes(render_ubl(doc_dict()).encode(), "a.xml")
    data = json.loads(doc.model_dump_json())
    assert data["invoice"]["gross_amount"]["value"] == "177.67"
    assert data["line_items"][0]["net_amount"] == "125.00"  # Decimal serialised as a string, not a float
    again = ExtractedInvoiceDocument.model_validate(data)
    assert again.invoice.gross_amount.as_decimal() == Decimal("177.67") and again == doc


def test_schema_contains_required_groups() -> None:
    doc = ExtractedInvoiceDocument(metadata=DocumentMetadata(
        document_id="D", filename="f", relative_path="f", file_extension=".pdf", size_bytes=0, sha256="0",
        detected_format=DocumentFormat.UNREADABLE, processing_timestamp=datetime.now(timezone.utc)))
    names = {name for name, _ in doc.header_fields()}
    assert {"supplier.name", "supplier.vat_id", "supplier.iban", "supplier.address", "customer.name", "customer.vat_id",
            "customer.address", "invoice.invoice_number", "invoice.invoice_date", "invoice.due_date",
            "invoice.purchase_order_reference", "invoice.currency", "invoice.net_amount", "invoice.vat_rate",
            "invoice.vat_amount", "invoice.gross_amount"} <= names
    assert set(LineItem.model_fields) >= {"description", "quantity", "unit", "unit_price", "net_amount", "vat_rate",
                                          "vat_amount", "gross_amount"}
    assert all(fv.status is FieldStatus.MISSING and fv.confidence == 0 for _, fv in doc.header_fields())


def _fv(method: ExtractionMethod, status: FieldStatus, conf: float, validation: ValidationStatus) -> FieldValue:
    fv = FieldValue(name="x", value="v", method=method, status=status, confidence=conf, validation_status=validation)
    adjust_field(fv)
    return fv


def test_confidence_caps_and_adjustments() -> None:
    assert _fv(ExtractionMethod.XML, FieldStatus.EXTRACTED, 0.95, ValidationStatus.VALID).confidence == 0.98
    assert _fv(ExtractionMethod.PDF_TEXT, FieldStatus.EXTRACTED, 0.95, ValidationStatus.VALID).confidence == 0.92
    assert _fv(ExtractionMethod.PDF_TEXT, FieldStatus.INFERRED, 0.85, ValidationStatus.VALID).confidence == 0.70
    assert _fv(ExtractionMethod.LLM, FieldStatus.UNCERTAIN, 0.40, ValidationStatus.VALID).confidence <= 0.43
    assert _fv(ExtractionMethod.LLM, FieldStatus.EXTRACTED, 0.90, ValidationStatus.VALID).confidence == 0.50
    assert _fv(ExtractionMethod.XML, FieldStatus.INVALID, 0.95, ValidationStatus.INVALID).confidence == 0.475
    assert _fv(ExtractionMethod.XML, FieldStatus.CONFLICTING, 0.95, ValidationStatus.VALID).confidence == pytest.approx(0.588)
    assert _fv(ExtractionMethod.PDF_TEXT, FieldStatus.UNCERTAIN, 0.80, ValidationStatus.NOT_CHECKED).confidence == 0.5
    missing = FieldValue(name="x", confidence=0.9)
    adjust_field(missing)
    assert missing.confidence == 0 and missing.status is FieldStatus.MISSING


def test_document_confidence_labels() -> None:
    good = processor().process_bytes(render_ubl(doc_dict()).encode(), "a.xml")
    assert good.confidence.label == "high" and good.confidence.required_fields_present == 7
    bad_xml = render_ubl(doc_dict()).replace("<cbc:PayableAmount currencyID=\"EUR\">177.67", "<cbc:PayableAmount currencyID=\"EUR\">177.67") \
        .replace("<cbc:TaxInclusiveAmount currencyID=\"EUR\">177.67", "<cbc:TaxInclusiveAmount currencyID=\"EUR\">190.00")
    bad = processor().process_bytes(bad_xml.encode(), "b.xml")
    assert bad.confidence.errors >= 1 and bad.confidence.score < good.confidence.score
    empty = processor().process_bytes(b"<?xml version='1.0'?><Invoice xmlns='urn:oasis:names:specification:ubl:schema:xsd:Invoice-2'/>",
                                      "c.xml")
    assert empty.confidence.label == "none" and empty.confidence.score == 0
