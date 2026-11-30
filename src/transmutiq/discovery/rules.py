"""Deterministic (rule-based) event extraction: the offline / mock mode of Stage 3.

The rules read only the free text of a record (subject, body, ticket
resolution) plus its direction, exactly like the LLM extractor. They do not use
the operational ``category`` field of e-mails and tickets; that field is kept
for an independent consistency check in the discovery quality report.

Each rule returns the same :class:`EventCandidate` schema as the Groq extractor,
so both paths go through the same resolution and validation. Rules emit an
event only when a phrase that states it is present, quote that phrase as
evidence, and never produce a time that the text or record does not support:

* the communication itself (an e-mail sent, a ticket opened) -> ``communication_time``
* a documented ticket resolution -> ``resolution_recorded`` (time only bounded by closure)
* an earlier event whose date the text states ("wartet seit dem 07.03.2025") -> ``stated_in_text``
* an earlier event without a stated date ("haben wir storniert") -> ``not_stated``

Planned or future dates ("Zahlung für den 25.03.2025 vorgesehen"), invoice dates
and due dates are never turned into events.

The phrase lists were written for the German and English correspondence of the
synthetic NordWerk data set; unfamiliar wording yields no event (low recall,
high precision), which is the documented trade-off of the offline mode.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from transmutiq.discovery.models import EventCandidate, SourceRecord, SourceType

RULES_VERSION = "rules-v1"

_MONTHS_EN = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

INVOICE_NUMBER_RE = re.compile(
    r"\b(?:Rechnungskopie|Rechnung|E-Rechnung|XRechnung|invoice)\s+(?:Nr\.\s*|no\.\s*)?"
    r"([A-Z]{0,4}-?\d[0-9A-Z/\-]*\d|\d{3,})", re.I)
PO_NUMBER_RE = re.compile(r"\b(45\d{8})\b")
DATE_DE_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")
DATE_EN_RE = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (\d{4})\b", re.I)


def parse_text_date(text: str) -> str | None:
    """First date written as DD.MM.YYYY or 'DD Mon YYYY' in ``text``, as ISO YYYY-MM-DD."""
    m = DATE_DE_RE.search(text)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).date().isoformat()
        except ValueError:
            return None
    m = DATE_EN_RE.search(text)
    if m:
        try:
            return datetime(int(m.group(3)), _MONTHS_EN[m.group(2)[:3].lower()], int(m.group(1))).date().isoformat()
        except ValueError:
            return None
    return None


def find_invoice_number(text: str) -> str | None:
    m = INVOICE_NUMBER_RE.search(text)
    return m.group(1) if m else None


def find_po_number(text: str) -> str | None:
    m = PO_NUMBER_RE.search(text)
    return m.group(1) if m else None


@dataclass(frozen=True)
class Rule:
    """One phrase rule. ``pattern`` must match the field named by ``field``."""

    name: str
    pattern: re.Pattern[str]
    activity: str
    basis: str = "communication_time"
    outcome: str = "completed"
    exception: str | None = None
    confidence: float = 0.9
    source_types: frozenset[SourceType] = frozenset({SourceType.EMAIL, SourceType.SUPPORT_TICKET})
    directions: frozenset[str] | None = None   # e-mail directions; None = any
    field: str = "body"                         # body | subject | resolution
    date_group: int | None = None               # regex group with the stated date (basis stated_in_text)


def _r(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I | re.S)


E = frozenset({SourceType.EMAIL})
T = frozenset({SourceType.SUPPORT_TICKET})
IN, OUT, INT = frozenset({"inbound"}), frozenset({"outbound"}), frozenset({"internal"})
_DATE = r"(\d{2}\.\d{2}\.\d{4}|\d{1,2} [A-Z][a-z]{2,8} \d{4})"

RULES: tuple[Rule, ...] = (
    # --- supplier e-mails -------------------------------------------------------------------
    Rule("invoice_submission", _r(r"anbei erhalten Sie unsere Rechnung.{0,240}?|please find attached our invoice.{0,240}?"),
         "Invoice received", confidence=0.95, source_types=E, directions=IN),
    Rule("invoice_copy_resent", _r(r"senden wir Ihnen die Rechnung erneut als Kopie.{0,240}?|"
                                   r"we are resending a copy of the invoice.{0,240}?"),
         "Invoice received", confidence=0.85, source_types=E, directions=IN),
    Rule("correction_reply", _r(r"Anbei erhalten Sie die Gutschrift sowie die korrigierte Rechnung|"
                                r"Please find attached the credit note and the corrected invoice"),
         "Clarification received", confidence=0.9, source_types=E, directions=IN),
    Rule("proof_reply", _r(r"anbei der gewünschte Nachweis|please find the requested document attached"),
         "Clarification received", confidence=0.9, source_types=E, directions=IN),
    Rule("po_reply", _r(r"Die richtige Bestellnummer lautet \d+|The correct purchase order number is \d+"),
         "Clarification received", confidence=0.9, source_types=E, directions=IN),
    Rule("phone_order_reply", _r(r"die Lieferung wurde telefonisch.{0,240}?bestellt|"
                                 r"the goods were ordered by phone.{0,240}?"),
         "Clarification received", exception="missing_po", confidence=0.85, source_types=E, directions=IN),
    Rule("payment_status_enquiry", _r(r"wann mit der Zahlung unserer\s+Rechnung[^?]*zu rechnen ist|"
                                      r"when we can expect payment of our invoice[^?]*"),
         "Payment status requested", outcome="requested", confidence=0.95, source_types=E, directions=IN),
    Rule("overdue_reminder", _r(r"am \d{2}\.\d{2}\.\d{4} fällig war|was due on .{0,240}? and remains unpaid"),
         "Payment reminder received", outcome="requested", exception="overdue_payment", confidence=0.9,
         source_types=E, directions=IN),
    Rule("master_data_change", _r(r"sich unsere Anschrift geändert hat|our new company address|"
                                  r"zukünftige Zahlungen ausschließlich auf folgendes Konto|"
                                  r"make all future payments exclusively to the following account"),
         "Supplier master data change requested", outcome="requested", confidence=0.9, source_types=E,
         directions=IN),
    # --- NordWerk AP e-mails to suppliers ------------------------------------------------------
    Rule("amount_query_quantity", _r(r"weicht von\s+unserer Bestellung.{0,240}?Mengenabweichung.{0,240}?|"
                                     r"does not agree with\s+our purchase order.{0,240}?quantity variance.{0,240}?"),
         "Supplier contacted", outcome="on_hold", exception="quantity_variance", source_types=E, directions=OUT),
    Rule("amount_query_calc", _r(r"weicht von\s+unserer Bestellung.{0,240}?Rechenfehler.{0,240}?|"
                                 r"does not agree with\s+our purchase order.{0,240}?calculation error.{0,240}?"),
         "Supplier contacted", outcome="on_hold", exception="calculation_error", source_types=E, directions=OUT),
    Rule("amount_query_price", _r(r"weicht von\s+unserer Bestellung.{0,240}?Preisabweichung.{0,240}?|"
                                  r"does not agree with\s+our purchase order.{0,240}?price variance.{0,240}?"),
         "Supplier contacted", outcome="on_hold", exception="price_variance", source_types=E, directions=OUT),
    Rule("vat_query", _r(r"die ausgewiesene Umsatzsteuer.{0,240}?nicht korrekt ist|the\s+VAT shown.{0,240}?is not correct"),
         "Supplier contacted", outcome="on_hold", exception="vat_issue", source_types=E, directions=OUT),
    Rule("bank_query", _r(r"angegebene Bankverbindung.{0,240}?können wir nicht verarbeiten|"
                          r"we cannot process the bank details.{0,240}?"),
         "Supplier contacted", outcome="on_hold", exception="bank_details_issue", source_types=E, directions=OUT),
    Rule("missing_po_query", _r(r"enthält keine\s+gültige Bestellnummer|does not show a\s+valid NordWerk purchase "
                                r"order number"),
         "Supplier contacted", outcome="on_hold", exception="missing_po", source_types=E, directions=OUT),
    Rule("po_reference_query", _r(r"Bestellnummer \d+\s+können wir Ihrem Unternehmen nicht zuordnen|"
                                  r"unable to match the purchase order number \d+"),
         "Supplier contacted", outcome="on_hold", exception="po_reference_invalid", source_types=E, directions=OUT),
    Rule("supplier_data_query", _r(r"stimmen nicht mit unseren Stammdaten überein|do not match our supplier records"),
         "Supplier contacted", outcome="on_hold", exception="supplier_data_mismatch", source_types=E,
         directions=OUT),
    Rule("general_query", _r(r"Rückfrage zu den abgerechneten Positionen|a question about the items billed"),
         "Supplier contacted", outcome="on_hold", exception="clarification_needed", source_types=E,
         directions=OUT),
    Rule("payment_returned_notice", _r(r"unsere Zahlung zu Ihrer Rechnung.{0,240}?von der Bank.{0,240}?zurückgegeben|"
                                       r"our payment for invoice.{0,240}?was returned by the bank"),
         "Supplier contacted", outcome="on_hold", exception="payment_returned", source_types=E, directions=OUT),
    Rule("payment_returned_past", _r(r"unsere Zahlung zu Ihrer Rechnung.{0,240}?von der Bank.{0,240}?zurückgegeben|"
                                     r"our payment for invoice.{0,240}?was returned by the bank"),
         "Payment failed", basis="not_stated", outcome="failed", exception="payment_returned", confidence=0.85,
         source_types=E, directions=OUT),
    Rule("duplicate_notice", _r(r"liegt uns bereits vor.{0,240}?|has already been received.{0,240}?"),
         "Duplicate invoice notified", outcome="rejected", exception="duplicate_suspected", source_types=E,
         directions=OUT),
    Rule("duplicate_cancelled", _r(r"Die erneut eingereichte Rechnung haben wir daher storniert.{0,240}?|"
                                   r"We have therefore cancelled the resubmitted copy.{0,240}?"),
         "Invoice rejected", basis="not_stated", outcome="rejected", exception="duplicate_suspected",
         confidence=0.85, source_types=E, directions=OUT),
    Rule("payment_status_reply", _r(r"befindet sich derzeit in Bearbeitung|is currently being processed"),
         "Payment status provided", outcome="informational", confidence=0.9, source_types=E, directions=OUT),
    # --- internal e-mails -----------------------------------------------------------------------
    Rule("goods_receipt_request", _r(r"finde ich im System keinen Wareneingang.{0,240}?"),
         "Goods receipt requested", outcome="requested", exception="missing_goods_receipt", source_types=E,
         directions=INT),
    Rule("goods_receipt_confirmation", _r(r"Ich bestätige die Ware hiermit"),
         "Goods receipt confirmed", source_types=E, directions=INT),
    Rule("approval_reminder", _r(r"wartet seit dem \S+ die Rechnung.{0,240}?auf deine Freigabe"),
         "Approval reminder sent", outcome="requested", exception="approval_delay", source_types=E,
         directions=INT),
    Rule("approval_escalation", _r(r"Ich habe die Freigabe daher an dich weitergeleitet"),
         "Approval escalated", outcome="requested", exception="approval_delay", source_types=E, directions=INT),
    Rule("approval_waiting_since", _r(r"wartet seit dem " + _DATE), "Approval requested", basis="stated_in_text",
         outcome="requested", confidence=0.8, source_types=E, directions=INT, date_group=1),
    # --- support tickets ------------------------------------------------------------------------
    Rule("einvoice_rejected", _r(r"vom Gateway mit einem Validierungsfehler abgewiesen.{0,240}?"),
         "E-invoice import error reported", outcome="failed", exception="e_invoice_validation_error",
         source_types=T),
    Rule("peppol_failure", _r(r"fehlgeschlagene Peppol-Zustellung"),
         "E-invoice import error reported", outcome="failed", exception="e_invoice_validation_error",
         confidence=0.8, source_types=T),
    Rule("einvoice_manual_entry", _r(r"Rechnung manuell erfasst.{0,240}?|Zustellung erfolgreich wiederholt"),
         "E-invoice import resolved", basis="resolution_recorded", source_types=T, field="resolution"),
    Rule("gr_missing_ticket", _r(r"ist kein\s+Wareneingang gebucht"),
         "Goods receipt requested", outcome="requested", exception="missing_goods_receipt", source_types=T),
    Rule("gr_confirmed_ticket", _r(r"Lieferung lt\. Lagerbuch erhalten"),
         "Goods receipt confirmed", basis="resolution_recorded", source_types=T, field="resolution"),
    Rule("approval_stuck_ticket", _r(r"Die Freigabe für Rechnung.{0,240}?ist seit \S+ offen"),
         "Approval delay reported", outcome="on_hold", exception="approval_delay", source_types=T),
    Rule("approval_open_since_ticket", _r(r"ist seit " + _DATE + r" offen"), "Approval requested",
         basis="stated_in_text", outcome="requested", confidence=0.8, source_types=T, date_group=1),
    Rule("approval_rerouted_ticket", _r(r"Freigabe an Vorgesetzte/n umgeleitet"),
         "Approval escalated", basis="resolution_recorded", outcome="requested", exception="approval_delay",
         source_types=T, field="resolution"),
    Rule("payment_returned_ticket", _r(r"wurde von der Bank zurückgegeben.{0,240}?"),
         "Payment failure reported", outcome="failed", exception="payment_returned", source_types=T),
    Rule("payment_returned_ticket_past", _r(r"Die Zahlung zu Rechnung \S+ wurde von der Bank zurückgegeben"),
         "Payment failed", basis="not_stated", outcome="failed", exception="payment_returned", confidence=0.85,
         source_types=T),
    Rule("overdue_call_ticket", _r(r"Lieferant ruft an:.{0,240}?fällig und ist noch nicht bezahlt"),
         "Payment reminder received", outcome="requested", exception="overdue_payment", source_types=T),
    Rule("overdue_call_answered", _r(r"Lieferant über voraussichtlichen Zahltermin informiert"),
         "Payment status provided", basis="resolution_recorded", outcome="informational", source_types=T,
         field="resolution"),
    Rule("blocked_invoice_question", _r(r"fragt nach der Zahlung von Rechnung.{0,240}?"),
         "Payment status requested", outcome="requested", source_types=T),
    Rule("payment_advice_request", _r(r"bittet um ein Zahlungsavis.{0,240}?"),
         "Supplier query received", outcome="requested", confidence=0.8, source_types=T),
    Rule("payment_advice_sent", _r(r"Zahlungsavis per E-Mail versendet"),
         "Payment status provided", basis="resolution_recorded", outcome="informational", confidence=0.8,
         source_types=T, field="resolution"),
    Rule("vat_question_ticket", _r(r"Lieferant fragt, ob.{0,240}?Reverse-Charge-Verfahren.{0,240}?"),
         "Supplier query received", outcome="requested", confidence=0.8, source_types=T),
    Rule("master_data_ticket", _r(r"neue Bankverbindung mit und bittet um Aktualisierung|"
                                  r"meldet einen neuen Ansprechpartner"),
         "Supplier master data change requested", outcome="requested", source_types=T),
    Rule("master_data_updated_ticket", _r(r"im Kreditorenstamm geändert|Kontaktdaten aktualisiert"),
         "Supplier master data updated", basis="resolution_recorded", source_types=T, field="resolution"),
)


def _field_text(record: SourceRecord, field: str) -> str:
    return (getattr(record, field) or "") if field in ("body", "subject", "resolution") else ""


def extract_with_rules(record: SourceRecord) -> list[EventCandidate]:
    """Apply every rule to the record; one candidate per matching rule (deterministic order)."""
    full_text = record.text
    invoice_number = find_invoice_number(full_text)
    po_number = find_po_number(full_text)
    candidates: list[EventCandidate] = []
    for rule in RULES:
        if record.source_type not in rule.source_types:
            continue
        if rule.directions is not None and (record.direction or "") not in rule.directions:
            continue
        match = rule.pattern.search(_field_text(record, rule.field))
        if not match:
            continue
        stated_date = None
        if rule.basis == "stated_in_text":
            stated_date = parse_text_date(match.group(rule.date_group or 0))
            if stated_date is None:
                continue  # never guess a date the text does not give
        candidates.append(EventCandidate(
            activity=rule.activity, timestamp_basis=rule.basis, stated_date=stated_date, stated_time=None,  # type: ignore[arg-type]
            invoice_number=invoice_number, purchase_order_number=po_number, outcome=rule.outcome,  # type: ignore[arg-type]
            exception_category=rule.exception, confidence=rule.confidence,  # type: ignore[arg-type]
            evidence=" ".join(match.group(0).split())))
    return candidates
