"""Stage 5: deterministic financial validation with Decimal, tolerances and country-aware VAT rates."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.stage5_support import config, doc_dict, processor
from transmutiq.data_generation.stage1.documents import render_ubl
from transmutiq.document_intelligence.models import (
    DocumentMetadata,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
    LineItem,
    TaxBreakdown,
    ValidationStatus,
)
from transmutiq.document_intelligence.samples import render_cii
from transmutiq.document_intelligence.validation import validate_document

REF = date(2026, 6, 30)


def make_doc(**values: str | None) -> ExtractedInvoiceDocument:
    from datetime import datetime, timezone

    from transmutiq.document_intelligence.models import DocumentFormat

    doc = ExtractedInvoiceDocument(metadata=DocumentMetadata(
        document_id="DOC-T", filename="t.pdf", relative_path="t.pdf", file_extension=".pdf", size_bytes=1, sha256="0",
        detected_format=DocumentFormat.DIGITAL_PDF, extraction_method=ExtractionMethod.PDF_TEXT,
        processing_timestamp=datetime.now(timezone.utc)))
    base = {"invoice.invoice_number": "R-1", "invoice.invoice_date": "2026-03-02", "supplier.name": "A GmbH",
            "invoice.currency": "EUR", "invoice.net_amount": "100.00", "invoice.vat_amount": "19.00",
            "invoice.gross_amount": "119.00", "supplier.vat_id": "DE192837463", "customer.name": "NordWerk GmbH",
            "supplier.country": "DE"}
    base.update(values)
    for key, value in base.items():
        if value is None:
            continue
        fv = doc.field(key)
        fv.value = value
        fv.method, fv.status, fv.confidence = ExtractionMethod.PDF_TEXT, FieldStatus.EXTRACTED, 0.85
    return doc


def codes(doc: ExtractedInvoiceDocument, **kw) -> set[str]:  # type: ignore[no-untyped-def]
    validate_document(doc, config(**kw), REF)
    return {f.code for f in doc.validation_findings}


def test_decimal_arithmetic_is_exact() -> None:
    doc = make_doc(**{"invoice.net_amount": "0.10", "invoice.vat_amount": "0.20", "invoice.gross_amount": "0.30"})
    assert "totals_mismatch" not in codes(doc)  # 0.1 + 0.2 == 0.3 exactly with Decimal (not with float)
    assert 0.1 + 0.2 != 0.3


@pytest.mark.parametrize("gross,mismatch", [("119.00", False), ("119.01", False), ("118.99", False), ("119.02", True)])
def test_total_tolerance_boundary(gross: str, mismatch: bool) -> None:
    doc = make_doc(**{"invoice.gross_amount": gross})
    assert ("totals_mismatch" in codes(doc)) is mismatch


def test_tolerance_is_configurable() -> None:
    doc = make_doc(**{"invoice.gross_amount": "119.05"})
    assert "totals_mismatch" not in codes(doc, amount_tolerance=Decimal("0.05"))


def test_validation_never_changes_values() -> None:
    doc = make_doc(**{"invoice.gross_amount": "150.00"})
    before = {k: f.value for k, f in doc.header_fields()}
    found = codes(doc)
    assert "totals_mismatch" in found
    assert {k: f.value for k, f in doc.header_fields()} == before
    gross = doc.invoice.gross_amount
    assert gross.status is FieldStatus.INVALID and gross.validation_status is ValidationStatus.INVALID
    finding = next(f for f in doc.validation_findings if f.code == "totals_mismatch")
    assert (finding.stated_value, finding.computed_value, finding.tolerance) == ("150.00", "119.00", "0.01")


def test_line_item_and_per_line_rounding() -> None:
    doc = make_doc()
    doc.line_items = [
        LineItem(quantity=Decimal("3"), unit_price=Decimal("0.3333"), net_amount=Decimal("1.00")),   # 0.9999 -> 1.00 ok
        LineItem(quantity=Decimal("7"), unit_price=Decimal("14.2857"), net_amount=Decimal("100.00")),  # 99.9999 ok
        LineItem(quantity=Decimal("2"), unit_price=Decimal("10.00"), net_amount=Decimal("20.05")),  # error
    ]
    validate_document(doc, config(), REF)
    errs = [f for f in doc.validation_findings if f.code == "line_amount_mismatch"]
    assert len(errs) == 1 and errs[0].computed_value == "20.00" and errs[0].field == "line_items[3]"
    assert "line_sum_mismatch" in {f.code for f in doc.validation_findings}  # 121.05 != 100.00 (warning for text)


def test_multiple_vat_rates_breakdown() -> None:
    doc = make_doc(**{"invoice.net_amount": "200.00", "invoice.vat_amount": "26.00", "invoice.gross_amount": "226.00"})
    doc.tax_breakdown = [TaxBreakdown(rate=Decimal("19"), taxable_amount=Decimal("100.00"), tax_amount=Decimal("19.00")),
                         TaxBreakdown(rate=Decimal("7"), taxable_amount=Decimal("100.00"), tax_amount=Decimal("7.00"))]
    assert not codes(doc) & {"vat_breakdown_amount_mismatch", "vat_breakdown_total_mismatch", "vat_breakdown_base_mismatch",
                             "vat_rate_unusual_for_country"}
    doc2 = make_doc(**{"invoice.net_amount": "200.00", "invoice.vat_amount": "26.00", "invoice.gross_amount": "226.00"})
    doc2.tax_breakdown = [TaxBreakdown(rate=Decimal("19"), taxable_amount=Decimal("100.00"), tax_amount=Decimal("19.00")),
                          TaxBreakdown(rate=Decimal("7"), taxable_amount=Decimal("100.00"), tax_amount=Decimal("7.50"))]
    assert {"vat_breakdown_amount_mismatch", "vat_breakdown_total_mismatch"} <= codes(doc2)


def test_vat_amount_against_header_rate_without_breakdown() -> None:
    assert "vat_amount_mismatch" in codes(make_doc(**{"invoice.vat_rate": "19", "invoice.vat_amount": "20.00",
                                                      "invoice.gross_amount": "120.00"}))
    assert "vat_amount_mismatch" not in codes(make_doc(**{"invoice.vat_rate": "19"}))


@pytest.mark.parametrize("country,rate,warn", [
    ("DE", "19", False), ("DE", "7", False), ("DE", "16", True), ("FR", "20", False), ("FR", "19", True),
    ("AT", "20", False), ("PL", "23", False), ("GB", "20", False), ("NL", "9", False), ("IT", "22", False),
])
def test_vat_rates_are_country_specific(country: str, rate: str, warn: bool) -> None:
    net = Decimal("100.00")
    vat = (net * Decimal(rate) / 100).quantize(Decimal("0.01"))
    doc = make_doc(**{"supplier.country": country, "invoice.vat_rate": rate, "invoice.vat_amount": str(vat),
                      "invoice.gross_amount": str(net + vat), "supplier.vat_id": None})
    assert ("vat_rate_unusual_for_country" in codes(doc)) is warn


def test_german_temporary_rate_2020() -> None:
    doc = make_doc(**{"invoice.invoice_date": "2020-09-01", "invoice.vat_rate": "16", "invoice.vat_amount": "16.00",
                      "invoice.gross_amount": "116.00"})
    validate_document(doc, config(max_invoice_age_days=5000), REF)
    assert "vat_rate_unusual_for_country" not in {f.code for f in doc.validation_findings}


def test_zero_rate_domestic_vs_cross_border() -> None:
    zero = {"invoice.vat_rate": "0", "invoice.vat_amount": "0.00", "invoice.gross_amount": "100.00"}
    assert "zero_rate_domestic" in codes(make_doc(**zero))
    assert "zero_rate_cross_border" in codes(make_doc(**zero, **{"supplier.country": "FR", "supplier.vat_id": None}))


@pytest.mark.parametrize("iban,code", [
    ("DE84990011220012345678", None), ("DE84990011220012345679", "iban_checksum_invalid"),
    ("DE8499001122001234567", "iban_length_invalid"), ("D!84", "iban_format_invalid"),
    ("GB14TEST60161331926819", None), ("ZZ12345678901234", "iban_country_unknown iban_checksum_invalid"),
])
def test_iban_structure_and_checksum(iban: str, code: str | None) -> None:
    found = codes(make_doc(**{"supplier.iban": iban}))
    iban_codes = {c for c in found if c.startswith("iban")}
    assert iban_codes == (set(code.split()) if code else set())


@pytest.mark.parametrize("vat_id,code", [
    ("DE192837463", None), ("DE192837464", "vat_id_checksum_invalid"), ("DE12345", "vat_id_format_invalid"),
    ("FR58683990587", None), ("ATU12345678", None), ("NL123456789B01", None), ("XX123", "vat_id_country_unknown"),
    ("GB123456789", None), ("CHE-123.456.789 MWST", None),
])
def test_vat_identifier_validation(vat_id: str, code: str | None) -> None:
    found = {c for c in codes(make_doc(**{"supplier.vat_id": vat_id})) if c.startswith("vat_id")}
    assert found == ({code} if code else set())


def test_dates_and_currency() -> None:
    assert "invoice_date_in_future" in codes(make_doc(**{"invoice.invoice_date": "2026-08-01"}))
    assert "due_date_before_invoice_date" in codes(make_doc(**{"invoice.due_date": "2026-02-01"}))
    assert "payment_term_unusually_long" in codes(make_doc(**{"invoice.due_date": "2027-03-01"}))
    assert "invoice_date_old" in codes(make_doc(**{"invoice.invoice_date": "2021-01-01"}))
    assert "currency_code_invalid" in codes(make_doc(**{"invoice.currency": "EURO"}))
    assert "currency_code_unrecognised" in codes(make_doc(**{"invoice.currency": "XYZ"}))
    clean = make_doc(**{"invoice.due_date": "2026-04-01"})
    assert not codes(clean) & {"invoice_date_in_future", "due_date_before_invoice_date", "currency_code_invalid"}
    assert clean.invoice.invoice_date.validation_status is ValidationStatus.VALID


def test_required_and_recommended_fields() -> None:
    doc = make_doc(**{"invoice.gross_amount": None, "supplier.vat_id": None})
    validate_document(doc, config(), REF)
    by_code = {(f.code, f.field): f.severity.value for f in doc.validation_findings}
    assert by_code[("required_field_missing", "invoice.gross_amount")] == "error"
    assert by_code[("recommended_field_missing", "supplier.vat_id")] == "warning"


def test_structured_document_line_sum_is_an_error() -> None:
    xml = render_ubl(doc_dict()).replace("<cbc:LineExtensionAmount currencyID=\"EUR\">149.30</cbc:LineExtensionAmount>",
                                         "<cbc:LineExtensionAmount currencyID=\"EUR\">150.30</cbc:LineExtensionAmount>")
    doc = processor().process_bytes(xml.encode(), "x.xml")
    sev = {f.code: f.severity.value for f in doc.validation_findings}
    assert sev["line_sum_mismatch"] == "error" and sev["line_total_differs_from_net"] == "warning"


def test_cii_multi_rate_document_validates_cleanly() -> None:
    d = doc_dict()
    d["lines"][1] = {**d["lines"][1], "vat_rate": "0.07", "vat_amount": "1.70", "gross_amount": "26.00"}
    d["totals"] = {"net_amount": "149.30", "vat_rate": "0.19", "vat_amount": "25.45", "gross_amount": "174.75"}
    doc = processor().process_bytes(render_cii(d, "en16931"), "multi.xml")
    assert [(t.rate, t.taxable_amount, t.tax_amount) for t in doc.tax_breakdown] == [
        (Decimal("19"), Decimal("125.00"), Decimal("23.75")), (Decimal("7"), Decimal("24.30"), Decimal("1.70"))]
    assert [f.code for f in doc.validation_findings if f.severity.value != "info"] == []
    assert doc.invoice.vat_rate.value is None


def test_planted_error_sample_findings() -> None:
    from tests.stage5_support import expectation, process_sample

    exp = expectation("edge_cases/xrechnung_with_errors.xml")["expected"]
    doc = process_sample("edge_cases/xrechnung_with_errors.xml")
    errors = {f.code for f in doc.validation_findings if f.severity.value == "error"}
    assert set(exp["validation_errors"]) <= errors
    assert doc.supplier.iban.status is FieldStatus.INVALID
