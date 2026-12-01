"""German/English labels for database codes (statuses, decisions, activities, roles).

Unknown codes are shown as they are stored instead of being guessed. Stage 6 finding titles and recommended
actions exist only in English in the warehouse; German answers show them with a German check-group label and the
rule code (documented limitation).
"""

from __future__ import annotations

from transmutiq.chatbot.schemas import Language

_L = dict[str, tuple[str, str]]  # code -> (German, English)

PROCESSING_STATUS: _L = {
    "received": ("eingegangen, noch nicht erfasst", "received, not yet registered"),
    "in_validation": ("in der Prüfung", "in validation"),
    "awaiting_approval": ("wartet auf Genehmigung", "awaiting approval"),
    "on_hold": ("angehalten (on hold)", "on hold"),
    "posted": ("gebucht", "posted"),
    "paid": ("bezahlt", "paid"),
    "rejected": ("abgelehnt (im operativen System erfasst)", "rejected (recorded in the operational system)"),
}
APPROVAL_STATUS: _L = {
    "not_required": ("keine Genehmigung erforderlich", "no approval required"),
    "pending": ("Genehmigung ausstehend", "approval pending"),
    "approved": ("genehmigt", "approved"),
    "rejected": ("in der Genehmigung abgelehnt", "rejected in approval"),
}
PAYMENT_STATUS: _L = {
    "paid": ("bezahlt", "paid"),
    "scheduled": ("zur Zahlung eingeplant", "scheduled for payment"),
    "unpaid": ("noch nicht bezahlt", "not yet paid"),
    "payment_failed": ("Zahlung fehlgeschlagen", "payment failed"),
    "not_payable": ("nicht zahlbar", "not payable"),
}
HOLD_REASON: _L = {
    "bank_details_issue": ("Problem mit der Bankverbindung", "bank details issue"),
    "quantity_variance": ("Mengenabweichung", "quantity variance"),
    "vat_issue": ("Umsatzsteuerproblem", "VAT issue"),
    "price_variance": ("Preisabweichung", "price variance"),
    "missing_po": ("fehlende Bestellung", "missing purchase order"),
    "missing_goods_receipt": ("fehlender Wareneingang", "missing goods receipt"),
}
DECISION: _L = {
    "APPROVE_SIMULATED": ("simulierte Freigabeempfehlung", "simulated approval recommendation"),
    "FLAG_FOR_REVIEW": ("zur Prüfung markiert", "flagged for review"),
    "ESCALATE_TO_HUMAN": ("an einen Menschen eskaliert", "escalated to a human reviewer"),
    "REJECT_SIMULATED": ("simulierte Ablehnungsempfehlung", "simulated rejection recommendation"),
}
CHECK_GROUP: _L = {
    "supplier_verification": ("Lieferantenprüfung", "supplier verification"),
    "invoice_validation": ("Rechnungsprüfung", "invoice validation"),
    "duplicate_detection": ("Dublettenprüfung", "duplicate detection"),
    "purchase_order_matching": ("Bestellabgleich", "purchase order matching"),
    "goods_receipt_matching": ("Wareneingangsabgleich", "goods receipt matching"),
    "payment_controls": ("Zahlungskontrollen", "payment controls"),
    "anomaly_detection": ("Auffälligkeitsindikatoren", "anomaly indicators"),
    "input_quality": ("Eingangsdatenqualität", "input data quality"),
    "evidence": ("Nachweislage", "evidence"),
}
SEVERITY: _L = {
    "info": ("Info", "info"), "low": ("niedrig", "low"), "medium": ("mittel", "medium"),
    "high": ("hoch", "high"), "critical": ("kritisch", "critical"),
}
REVIEW_STATUS: _L = {
    "pending": ("Prüfung durch einen Menschen ausstehend", "human review pending"),
    "reviewed": ("von einem Menschen geprüft", "reviewed by a human"),
    "closed": ("abgeschlossen", "closed"),
}
PRIORITY: _L = {"urgent": ("dringend", "urgent"), "high": ("hoch", "high"), "normal": ("normal", "normal"),
                "low": ("niedrig", "low")}
EMAIL_TEMPLATE: _L = {
    "missing_purchase_order": ("fehlende Bestellung", "missing purchase order"),
    "incorrect_invoice_amount": ("falscher Rechnungsbetrag", "incorrect invoice amount"),
    "vat_discrepancy": ("Umsatzsteuerabweichung", "VAT discrepancy"),
    "missing_goods_receipt": ("fehlender Wareneingang", "missing goods receipt"),
    "duplicate_invoice": ("doppelte Rechnung", "duplicate invoice"),
    "invalid_invoice_details": ("ungültige Rechnungsangaben", "invalid invoice details"),
    "supplier_master_data_clarification": ("Klärung der Lieferantenstammdaten", "supplier master data clarification"),
}
ACTIVITY: _L = {
    "Invoice received": ("Rechnung eingegangen", "Invoice received"),
    "Invoice registered": ("Rechnung erfasst", "Invoice registered"),
    "Supplier identified": ("Lieferant identifiziert", "Supplier identified"),
    "Invoice validated": ("Rechnung geprüft", "Invoice validated"),
    "PO matched": ("Bestellung abgeglichen", "PO matched"),
    "Goods receipt matched": ("Wareneingang abgeglichen", "Goods receipt matched"),
    "Approval requested": ("Genehmigung angefordert", "Approval requested"),
    "Approval reminder sent": ("Erinnerung zur Genehmigung gesendet", "Approval reminder sent"),
    "Approval escalated": ("Genehmigung eskaliert", "Approval escalated"),
    "Approval completed": ("Genehmigung abgeschlossen", "Approval completed"),
    "Exception detected": ("Ausnahme erkannt", "Exception detected"),
    "Supplier contacted": ("Lieferant kontaktiert", "Supplier contacted"),
    "Internal clarification requested": ("Interne Klärung angefordert", "Internal clarification requested"),
    "Clarification received": ("Klärung erhalten", "Clarification received"),
    "Invoice corrected": ("Rechnung korrigiert", "Invoice corrected"),
    "Invoice posted": ("Rechnung gebucht", "Invoice posted"),
    "Payment scheduled": ("Zahlung eingeplant", "Payment scheduled"),
    "Payment completed": ("Zahlung ausgeführt", "Payment completed"),
    "Payment failed": ("Zahlung fehlgeschlagen", "Payment failed"),
    "Invoice rejected": ("Rechnung abgelehnt", "Invoice rejected"),
}
ROLE: _L = {
    "warehouse_lead": ("Lagerleitung", "warehouse lead"),
    "head_of_finance": ("Leitung Finanzen", "head of finance"),
    "plant_manager": ("Werksleitung", "plant manager"),
    "cost_center_manager": ("Kostenstellenverantwortliche/r", "cost centre manager"),
    "procurement_manager": ("Einkaufsleitung", "procurement manager"),
    "cfo": ("CFO", "CFO"),
}
PROCESSING_STAGE: _L = {
    "receipt_to_registration": ("Eingang bis Erfassung", "receipt to registration"),
    "registration_to_validation": ("Erfassung bis Prüfung", "registration to validation"),
    "validation_to_approval": ("Prüfung bis Genehmigung", "validation to approval"),
    "approval_to_posting": ("Genehmigung bis Buchung", "approval to posting"),
    "validation_to_posting": ("Prüfung bis Buchung", "validation to posting"),
    "posting_to_payment": ("Buchung bis Zahlung", "posting to payment"),
    "receipt_to_payment": ("Eingang bis Zahlung", "receipt to payment"),
    "total_observed": ("gesamte beobachtete Dauer", "total observed duration"),
}
PAYMENT_RECORD_STATUS: _L = {
    "executed": ("ausgeführt", "executed"), "scheduled": ("eingeplant", "scheduled"),
    "returned": ("zurückgebucht", "returned"),
}


def label(table: _L, code: object, lang: Language) -> str:
    """Translated label for ``code``; unknown codes are returned unchanged."""
    if code is None:
        return "—"
    pair = table.get(str(code))
    if pair is None:
        return str(code)
    return pair[0] if lang is Language.DE else pair[1]


def department(row: dict, lang: Language, prefix: str = "") -> str | None:
    de, en = row.get(f"{prefix}department_name_de"), row.get(f"{prefix}department_name")
    return (de or en) if lang is Language.DE else (en or de)
