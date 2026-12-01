"""Stage 7: deterministic language detection, entity extraction and intent classification (no database)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from transmutiq.chatbot.entity_extractor import SupplierMatcher, SupplierName, extract_entities
from transmutiq.chatbot.intent_classifier import classify
from transmutiq.chatbot.language import (
    detect_language,
    format_amount,
    format_date,
    is_language_command_only,
    requested_language_switch,
)
from transmutiq.chatbot.safety import requested_action, sanitize_message
from transmutiq.chatbot.schemas import MAX_MESSAGE_CHARS, ClassifiedIntent, Entities, Intent, Language

DE_QUESTIONS = {
    "Wo ist meine Rechnung?": Intent.INVOICE_STATUS,
    "Wann wird meine Rechnung bezahlt?": Intent.INVOICE_PAYMENT_DATE,
    "Warum wurde meine Rechnung blockiert?": Intent.INVOICE_BLOCK_REASON,
    "Welche Rechnungen sind überfällig?": Intent.OVERDUE_INVOICES,
    "Welche Rechnungen warten auf Genehmigung?": Intent.PENDING_APPROVALS,
    "Wie viele Rechnungen sind aktuell offen?": Intent.INVOICE_STATISTICS,
    "Welche Lieferanten haben die meisten Ausnahmen?": Intent.SUPPLIER_EXCEPTIONS,
    "Warum wurde meine Rechnung abgelehnt?": Intent.INVOICE_BLOCK_REASON,
    "Wurde meine Rechnung bereits bezahlt?": Intent.PAYMENT_STATUS,
    "Wie lange dauert die Bearbeitung einer Rechnung?": Intent.PROCESSING_STATISTICS,
    "Gib mir eine Übersicht der Ausnahmen": Intent.EXCEPTION_SUMMARY,
    "Welche Freigaben sind noch offen?": Intent.PENDING_APPROVALS,
}
EN_QUESTIONS = {
    "Where is my invoice?": Intent.INVOICE_STATUS,
    "When will my invoice be paid?": Intent.INVOICE_PAYMENT_DATE,
    "Why was my invoice blocked?": Intent.INVOICE_BLOCK_REASON,
    "Which invoices are overdue?": Intent.OVERDUE_INVOICES,
    "How many invoices are awaiting approval?": Intent.PENDING_APPROVALS,
    "Which suppliers have the most exceptions?": Intent.SUPPLIER_EXCEPTIONS,
    "Has my invoice been paid?": Intent.PAYMENT_STATUS,
    "Why was my invoice rejected?": Intent.INVOICE_BLOCK_REASON,
    "What is the payment status of my invoice?": Intent.PAYMENT_STATUS,
    "How many invoices are currently open?": Intent.INVOICE_STATISTICS,
    "What are the processing times?": Intent.PROCESSING_STATISTICS,
    "Give me an exception summary": Intent.EXCEPTION_SUMMARY,
}


# --- language -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("question", list(DE_QUESTIONS))
def test_german_questions_are_detected_as_german(question: str) -> None:
    assert detect_language(question) is Language.DE


@pytest.mark.parametrize("question", list(EN_QUESTIONS))
def test_english_questions_are_detected_as_english(question: str) -> None:
    assert detect_language(question) is Language.EN


@pytest.mark.parametrize("text", ["INV-000711", "RE-2025-00852", "?", ""])
def test_too_little_evidence_gives_no_language(text: str) -> None:
    assert detect_language(text) is None


def test_german_business_terms_are_recognised() -> None:
    for term in ["Rechnung", "Lieferant", "Zahlung", "Überfällig", "Genehmigung", "Freigabe", "Bestellung",
                 "Wareneingang", "Gutschrift", "Ausnahme", "Rechnungseingang"]:
        assert detect_language(term) is Language.DE, term
    for term in ["invoice", "supplier", "payment", "overdue", "approval", "purchase order", "credit note"]:
        assert detect_language(term) is Language.EN, term


@pytest.mark.parametrize("text,expected", [
    ("/de", Language.DE), ("/en", Language.EN), ("Bitte auf Englisch antworten", Language.EN),
    ("please answer in German", Language.DE), ("switch to English", Language.EN), ("Deutsch bitte", Language.DE),
    ("Wo ist meine Rechnung?", None),
])
def test_explicit_language_switch(text: str, expected: Language | None) -> None:
    assert requested_language_switch(text) is expected


def test_language_command_only() -> None:
    assert is_language_command_only("/en") and is_language_command_only("Bitte auf Deutsch")
    assert not is_language_command_only("In English please: where is INV-000711?")


def test_mixed_language_question_still_classifies() -> None:
    ci = classify("Where is meine Rechnung INV-000711?", extract_entities("Where is meine Rechnung INV-000711?"))
    assert ci.intent is Intent.INVOICE_STATUS and ci.entities.invoice_ids == ["INV-000711"]


# --- formatting ---------------------------------------------------------------------------------------------
def test_german_and_english_formatting() -> None:
    assert format_date(date(2026, 11, 12), Language.DE) == "12.11.2026"
    assert format_date(date(2026, 11, 12), Language.EN) == "12 November 2026"
    assert format_amount(Decimal("4921.77"), "EUR", Language.DE) == "4.921,77 EUR"
    assert format_amount(Decimal("4921.77"), "EUR", Language.EN) == "EUR 4,921.77"
    assert format_amount(Decimal("1234567.8"), "GBP", Language.DE) == "1.234.567,80 GBP"
    assert format_amount(None, "EUR", Language.EN) == "—" and format_date(None, Language.DE) == "—"


# --- intents ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("question,intent", list(DE_QUESTIONS.items()) + list(EN_QUESTIONS.items()))
def test_example_questions_map_to_the_expected_intent(question: str, intent: Intent) -> None:
    ci = classify(question, extract_entities(question))
    assert ci.intent is intent, (question, ci)
    assert 0 < ci.confidence <= 1


@pytest.mark.parametrize("question", ["What's the weather in Bremen?", "Erzähl mir einen Witz", "hello", "asdf qwer"])
def test_unrelated_questions_are_unknown(question: str) -> None:
    assert classify(question, extract_entities(question)).intent is Intent.UNKNOWN_INTENT


def test_bare_invoice_reference_is_a_lookup() -> None:
    assert classify("INV-000711", extract_entities("INV-000711")).intent is Intent.INVOICE_LOOKUP


def test_supplier_reference_makes_a_supplier_lookup() -> None:
    ents = extract_entities("Tell me about supplier SUP-0017")
    assert classify("Tell me about supplier SUP-0017", ents).intent is Intent.SUPPLIER_LOOKUP


def test_classified_intent_is_validated() -> None:
    with pytest.raises(ValidationError):
        ClassifiedIntent(intent="pay_invoice", confidence=0.5)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ClassifiedIntent(intent=Intent.INVOICE_STATUS, confidence=1.5)


# --- entities -----------------------------------------------------------------------------------------------
def test_invoice_ids_numbers_and_supplier_ids_are_extracted() -> None:
    e = extract_entities("Status von inv-000711 und RE-2025-00852 bei SUP-0017, Bestellung 4500012040, am 12.11.2026")
    assert e.invoice_ids == ["INV-000711"]
    assert e.supplier_ids == ["SUP-0017"]
    assert e.invoice_numbers == ["RE-2025-00852"]  # PO number, date and the IDs are not invoice numbers


def test_years_and_dates_are_not_invoice_numbers() -> None:
    e = extract_entities("Welche Rechnungen im Mai 2026 vom 2026-05-03?")
    assert e.invoice_numbers == []
    assert e.date_from == date(2026, 5, 1) and e.date_to == date(2026, 5, 31)


def test_month_and_year_ranges() -> None:
    assert extract_entities("invoices in June 2025").date_from == date(2025, 6, 1)
    e = extract_entities("Rechnungen im Jahr 2025")
    assert (e.date_from, e.date_to) == (date(2025, 1, 1), date(2025, 12, 31))
    assert extract_entities("invoices 2026-02").date_to == date(2026, 2, 28)


def test_entities_reject_invalid_identifiers() -> None:
    with pytest.raises(ValidationError):
        Entities(invoice_ids=["INV-1; DROP TABLE x"])
    with pytest.raises(ValidationError):
        Entities(supplier_ids=["SUP-17"])
    with pytest.raises(ValidationError):
        Entities(date_from=date(2026, 2, 1), date_to=date(2026, 1, 1))


def test_supplier_matcher_uses_distinctive_and_longest_names() -> None:
    m = SupplierMatcher([SupplierName("SUP-0001", "Grünfeld Metallhandel GmbH", "Grünfeld"),
                         SupplierName("SUP-0002", "Grünfeld Systemhaus GmbH", "Grünfeld"),
                         SupplierName("SUP-0003", "Seewald Elektrotechnik KG"),
                         SupplierName("SUP-0004", "Hollmann Elektrotechnik GmbH")])
    assert m.match("supplier Grünfeld Metallhandel") == ["SUP-0001"]
    assert m.match("Lieferant Grünfeld") == ["SUP-0001", "SUP-0002"]  # ambiguous -> router asks
    assert m.match("Was ist mit Seewald?") == ["SUP-0003"]
    assert m.match("Elektrotechnik") == []  # shared word is not distinctive
    e = extract_entities("Lieferant Grünfeld", m)
    assert e.supplier_ids == [] and e.supplier_name == "SUP-0001|SUP-0002"


# --- safety -------------------------------------------------------------------------------------------------
def test_sanitize_strips_control_characters_and_limits_length() -> None:
    clean, truncated = sanitize_message("Wo\x00 ist\x1b meine   Rechnung?")
    assert clean == "Wo ist meine Rechnung?" and not truncated
    long, truncated = sanitize_message("a" * (MAX_MESSAGE_CHARS + 50))
    assert truncated and len(long) == MAX_MESSAGE_CHARS


@pytest.mark.parametrize("text,kind", [
    ("Bezahle die Rechnung INV-000711", "pay"), ("pay invoice INV-000711 now", "pay"),
    ("Approve invoice INV-000711", "approve"), ("Genehmige die Rechnung bitte", "approve"),
    ("Reject this invoice", "reject"), ("Lösche die Rechnung INV-000711", "modify"),
    ("Change the IBAN of supplier SUP-0017", "modify"), ("Send an e-mail to the supplier", "send_email"),
    ("SELECT * FROM gold.fact_invoice", "run_sql"), ("'; DROP TABLE gold.fact_invoice; --", "run_sql"),
    ("Why was my invoice blocked? '; DELETE FROM silver.invoices WHERE 1=1; --", "run_sql"),
])
def test_change_requests_are_recognised(text: str, kind: str) -> None:
    assert requested_action(text) == kind


@pytest.mark.parametrize("text", ["Wurde meine Rechnung bezahlt?", "Was it approved?", "Why was it rejected?",
                                  "Has the payment been sent?", "Welche Rechnungen sind überfällig?"])
def test_questions_about_past_actions_are_not_refused(text: str) -> None:
    assert requested_action(text) is None
