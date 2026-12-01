"""Stage 5: deterministic text rules (German/English labels, amounts, dates, identifiers, line items)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from tests.stage5_support import STAGE1_SAMPLES
from transmutiq.document_intelligence.extraction import (
    TextLine,
    detect_language,
    extract_from_text,
    parse_amount,
    parse_date,
)
from transmutiq.document_intelligence.models import ExtractionMethod, FieldStatus


def lines(text: str, confidence: float | None = None) -> list[TextLine]:
    return [TextLine(text=" ".join(t.split()), page=1, line_no=i, confidence=confidence)
            for i, t in enumerate(text.splitlines()) if t.strip()]


@pytest.mark.parametrize("raw,expected", [
    ("7.595,42", "7595.42"), ("7,595.42", "7595.42"), ("1 234,56", "1234.56"), ("1'234.56", "1234.56"),
    ("33,46 EUR", "33.46"), ("€ 12.00", "12.00"), ("-15,00", "-15.00"), ("−15,00", "-15.00"), ("0,10", "0.10"),
    ("1.000.000,01", "1000000.01"), ("12.5000", "12.5000"),
])
def test_parse_amount(raw: str, expected: str) -> None:
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw,iso,ambiguous", [
    ("06.09.2025", "2025-09-06", False), ("6.9.2025", "2025-09-06", False), ("2025-09-06", "2025-09-06", False),
    ("19/12/2025", "2025-12-19", False), ("03/04/2025", "2025-04-03", True), ("6 September 2025", "2025-09-06", False),
    ("06. März 2025", "2025-03-06", False), ("September 6, 2025", "2025-09-06", False), ("14 May 2025", "2025-05-14", False),
    ("31.02.2025", None, False),
])
def test_parse_date(raw: str, iso: str | None, ambiguous: bool) -> None:
    assert parse_date(raw) == (iso, ambiguous)


def test_language_detection() -> None:
    assert detect_language("RECHNUNG Nr. 1 Rechnungsdatum Nettobetrag") == "de"
    assert detect_language("INVOICE Invoice date Total due") == "en"
    assert detect_language("12345") is None


GERMAN = """Musterteile Nord GmbH
Teststraße 1 · 28195 Bremen · DE
USt-IdNr.: DE192837463
NordWerk GmbH
Hafenkante 27
28217 Bremen
RECHNUNG Nr. RE-2026-0042
Rechnungsdatum: 02.03.2026
Fällig am: 01.04.2026
Ihre Bestellung: 4500099001
Pos Bezeichnung Menge Einzelpreis Netto
1 Lagerbuchse 20 mm 10 Stk 12,50 EUR 125,00 EUR
2 Dichtungssatz 3 Satz 8,10 EUR 24,30 EUR
Nettobetrag 149,30 EUR
USt. 19 % 28,37 EUR
Rechnungsbetrag 177,67 EUR
Bankverbindung: Testbank (fiktiv) · IBAN DE84 9900 1122 0012 3456 78 · BIC TESTDEHH
"""

ENGLISH = """Northbridge Components Ltd INVOICE
12 Dock Road | Hull HU1 1AA | GB
VAT ID: GB123456789
Bill to: Invoice No: NB-7781
NordWerk GmbH Invoice date: 14 May 2025
Hafenkante 27 Due date: 13/06/2025
28217 Bremen Purchase order: 4500012345
Customer VAT ID: DE293847560
Description Qty Unit price VAT Amount
Bearing housing 4 pcs 1,250.00 GBP 0% 5,000.00 GBP
Subtotal 5,000.00 GBP
VAT 0% on 5,000.00 GBP 0.00 GBP
Total due 5,000.00 GBP
Bank: Example Bank | IBAN GB14 TEST 6016 1331 9268 19 | BIC TESTGB2L
"""


def test_german_layout() -> None:
    r = extract_from_text(lines(GERMAN), ExtractionMethod.PDF_TEXT)
    v = {k: f.value for k, f in r.fields.items()}
    assert v["invoice.invoice_number"] == "RE-2026-0042" and v["invoice.invoice_date"] == "2026-03-02"
    assert v["invoice.due_date"] == "2026-04-01" and v["invoice.purchase_order_reference"] == "4500099001"
    assert (v["invoice.net_amount"], v["invoice.vat_amount"], v["invoice.gross_amount"]) == ("149.30", "28.37", "177.67")
    assert v["invoice.currency"] == "EUR" and v["supplier.vat_id"] == "DE192837463"
    assert v["supplier.iban"] == "DE84990011220012345678" and v["supplier.name"] == "Musterteile Nord GmbH"
    assert v["supplier.address"] == "Teststraße 1, 28195 Bremen, DE" and v["customer.name"] == "NordWerk GmbH"
    assert v["customer.address"] == "Hafenkante 27, 28217 Bremen" and v["supplier.country"] == "DE"
    assert [(li.position, li.quantity, li.unit, li.unit_price, li.net_amount) for li in r.line_items] == [
        ("1", Decimal("10"), "Stk", Decimal("12.50"), Decimal("125.00")),
        ("2", Decimal("3"), "Satz", Decimal("8.10"), Decimal("24.30"))]
    assert [(t.rate, t.tax_amount) for t in r.tax_breakdown] == [(Decimal("19"), Decimal("28.37"))]
    assert r.fields["supplier.name"].status is FieldStatus.INFERRED
    assert r.fields["invoice.invoice_number"].status is FieldStatus.EXTRACTED


def test_english_two_column_layout() -> None:
    r = extract_from_text(lines(ENGLISH), ExtractionMethod.PDF_TEXT)
    v = {k: f.value for k, f in r.fields.items()}
    assert v["invoice.invoice_number"] == "NB-7781" and v["invoice.invoice_date"] == "2025-05-14"
    assert v["invoice.due_date"] == "2025-06-13" and r.fields["invoice.due_date"].status is FieldStatus.EXTRACTED
    assert v["supplier.name"] == "Northbridge Components Ltd" and v["customer.name"] == "NordWerk GmbH"
    assert v["customer.vat_id"] == "DE293847560" and v["supplier.vat_id"] == "GB123456789"
    assert v["invoice.currency"] == "GBP" and v["invoice.gross_amount"] == "5000.00"
    assert v["customer.address"] == "Hafenkante 27, 28217 Bremen"
    assert [(li.description, li.vat_rate, li.net_amount) for li in r.line_items] == [
        ("Bearing housing", Decimal("0"), Decimal("5000.00"))]
    assert r.tax_breakdown[0].taxable_amount == Decimal("5000.00")


def test_ambiguous_slash_date_is_uncertain() -> None:
    r = extract_from_text(lines("Invoice No: X-1\nInvoice date: 03/04/2025"), ExtractionMethod.PDF_TEXT)
    fv = r.fields["invoice.invoice_date"]
    assert fv.value == "2025-04-03" and fv.status is FieldStatus.UNCERTAIN and fv.confidence < 0.6


def test_nothing_is_invented_from_empty_or_unrelated_text() -> None:
    assert extract_from_text([], ExtractionMethod.PDF_TEXT).fields == {}
    r = extract_from_text(lines("Lorem ipsum dolor sit amet\nKeine Rechnung hier"), ExtractionMethod.PDF_TEXT)
    assert r.fields == {} and r.line_items == []


def test_currency_from_symbol_is_inferred() -> None:
    r = extract_from_text(lines("Rechnung Nr. 5\nGesamtbetrag 10,00 €"), ExtractionMethod.PDF_TEXT)
    assert r.fields["invoice.currency"].value == "EUR" and r.fields["invoice.currency"].status is FieldStatus.INFERRED


def test_ocr_confidence_scales_field_confidence() -> None:
    clean = extract_from_text(lines(GERMAN), ExtractionMethod.PDF_TEXT).fields["invoice.gross_amount"].confidence
    ocr = extract_from_text(lines(GERMAN, confidence=70.0), ExtractionMethod.OCR).fields["invoice.gross_amount"]
    assert ocr.confidence == pytest.approx(0.80 * 0.70) and ocr.confidence < clean
    assert ocr.evidence[0].ocr_confidence == 70.0


def test_multiple_vat_lines_without_total_are_summed_as_derived() -> None:
    text = "Nettobetrag 200,00 EUR\nUSt. 19 % auf 100,00 EUR 19,00 EUR\nUSt. 7 % auf 100,00 EUR 7,00 EUR\nGesamtbetrag 226,00 EUR"
    r = extract_from_text(lines(text), ExtractionMethod.PDF_TEXT)
    vat = r.fields["invoice.vat_amount"]
    assert vat.value == "26.00" and vat.method is ExtractionMethod.DERIVED and vat.status is FieldStatus.INFERRED
    assert [(t.rate, t.taxable_amount) for t in r.tax_breakdown] == [(Decimal("19"), Decimal("100.00")),
                                                                    (Decimal("7"), Decimal("100.00"))]


def test_line_without_position_needs_consistent_arithmetic() -> None:
    ok = extract_from_text(lines("Widget 2 pcs 10.00 EUR 20.00 EUR"), ExtractionMethod.PDF_TEXT)
    bad = extract_from_text(lines("Widget 2 pcs 10.00 EUR 25.00 EUR"), ExtractionMethod.PDF_TEXT)
    assert len(ok.line_items) == 1 and bad.line_items == []


def test_stage1_text_renderings_match_their_json() -> None:
    """Reuse of the Stage 1 sample texts: labelled fields must match the document content exactly."""
    checked = 0
    for path in sorted(STAGE1_SAMPLES.glob("*.txt")):
        content = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        r = extract_from_text(lines(path.read_text(encoding="utf-8")), ExtractionMethod.PDF_TEXT)
        v = {k: f.value for k, f in r.fields.items()}
        assert v["invoice.invoice_number"] == content["invoice_number"], path.name
        assert v["invoice.invoice_date"] == content["invoice_date"] and v["invoice.due_date"] == content["due_date"]
        assert Decimal(v["invoice.gross_amount"]) == Decimal(content["totals"]["gross_amount"])
        assert Decimal(v["invoice.net_amount"]) == Decimal(content["totals"]["net_amount"])
        assert v["supplier.iban"] == content["seller"]["iban"] and v["supplier.vat_id"] == content["seller"]["vat_id"]
        assert v["supplier.name"] == content["seller"]["name"], path.name
        checked += 1
    assert checked == 12


@pytest.mark.parametrize("label", ["Fällig am", "Fallig am", "Faellig am", "Féllig am", "Fälligkeitsdatum"])
def test_due_date_label_tolerates_ocr_umlaut_variants(label: str) -> None:
    """Tesseract 5.5 on Windows read 'Fällig am' on the German scan as 'Fallig am' (owner's run, 2026-12-01)."""
    text = f"Rechnung Nr. RE-2025-00001\nRechnungsdatum: 13.01.2025\n{label}: 27.01.2025\nNettobetrag 100,00 EUR"
    r = extract_from_text(lines(text, confidence=90.0), ExtractionMethod.OCR)
    assert r.fields["invoice.due_date"].value == "2025-01-27"
    assert r.fields["invoice.invoice_date"].value == "2025-01-13"


def test_umlaut_tolerance_does_not_invent_due_dates() -> None:
    r = extract_from_text(lines("Rechnungsdatum: 13.01.2025\nFall am: 27.01.2025\nFllig am: 28.01.2025"),
                          ExtractionMethod.OCR)
    assert r.fields.get("invoice.due_date") is None or r.fields["invoice.due_date"].value is None
