"""German supplier e-mail drafts with English explanations (deterministic templates; never sent).

One draft per correspondence type and invoice. Drafts contain only what the supplier needs to act: their own
invoice number, date and (for amount/VAT questions) their own amounts. IBANs are masked, internal risk scores,
internal ids and other suppliers' data are never included. Every draft is stored with status 'draft_not_sent'
and is editable; the system has no function that sends e-mail.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable
from datetime import date

from transmutiq.agents.config import AgentConfig, EmailTemplate
from transmutiq.agents.context import mask_iban
from transmutiq.agents.schemas import AgentInvoiceInput, Decision, EmailDraft, Finding

SIGNATURE = "Mit freundlichen Grüßen\n\nKreditorenbuchhaltung\nNordWerk GmbH"
DRAFT_FOOTER = "[ENTWURF – nicht versendet. Vor dem Versand prüfen und bearbeiten. Synthetische Demonstrationsdaten.]"


def _d(value: str | None) -> str:
    if not value:
        return "–"
    try:
        return date.fromisoformat(value[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return value


def _amount(value: str | None) -> str:
    if value is None:
        return "–"
    try:
        whole, _, frac = f"{float(value):,.2f}".partition(".")
        return whole.replace(",", ".") + "," + frac
    except ValueError:
        return value


Phrase = Callable[[Finding], str]
#: German description of each supplier-relevant finding. Values come from the invoice itself or the agreement.
DE_ISSUES: dict[str, Phrase] = {
    "INPUT_DOCUMENT_UNREADABLE": lambda f: "Das übermittelte Dokument konnte nicht verarbeitet werden "
                                           "(beschädigt, verschlüsselt oder kein Rechnungsformat).",
    "INPUT_REQUIRED_FIELD_MISSING": lambda f: f"Eine Pflichtangabe fehlt: {_FIELD_DE.get(f.field_name or '', f.field_name)}.",
    "SUPPLIER_MASTER_DATA_INCOMPLETE": lambda f: "Für die Vervollständigung unserer Lieferantenstammdaten benötigen "
                                                 "wir noch einzelne Angaben (z. B. USt-IdNr., Zahlungsbedingungen "
                                                 "oder BIC).",
    "SUPPLIER_NAME_MISMATCH": lambda f: f"Der Firmenname auf der Rechnung („{f.observed_value}“) weicht von dem bei "
                                        f"uns hinterlegten Namen („{f.expected_value}“) ab.",
    "SUPPLIER_VAT_ID_MISMATCH": lambda f: f"Die auf der Rechnung angegebene USt-IdNr. ({f.observed_value}) weicht von "
                                          "der bei uns hinterlegten USt-IdNr. ab.",
    "SUPPLIER_VAT_ID_MISSING": lambda f: "Auf der Rechnung fehlt Ihre Umsatzsteuer-Identifikationsnummer.",
    "SUPPLIER_VAT_ID_FORMAT_INVALID": lambda f: f"Die angegebene USt-IdNr. ({f.observed_value}) hat kein gültiges "
                                                "Format.",
    "SUPPLIER_VAT_ID_COUNTRY_MISMATCH": lambda f: "Das Länderkennzeichen der USt-IdNr. passt nicht zu Ihrem "
                                                  "Firmensitz.",
    "INVOICE_IBAN_INVALID": lambda f: f"Die angegebene IBAN ({f.observed_value}) ist ungültig (Prüfziffer bzw. Länge "
                                      "stimmt nicht).",
    "INVOICE_IBAN_MISMATCH": lambda f: f"Die IBAN auf der Rechnung ({f.observed_value}) weicht von der bei uns "
                                       f"hinterlegten Bankverbindung ({f.expected_value}) ab.",
    "FIN_CURRENCY_INVALID": lambda f: "Die Währungsangabe fehlt oder ist ungültig.",
    "FIN_VAT_RATE_UNEXPECTED": lambda f: f"Der ausgewiesene Steuersatz ({f.observed_value} %) entspricht nicht dem "
                                         f"für diese Leistung erwarteten Steuersatz ({f.expected_value} %).",
    "FIN_VAT_AMOUNT_MISMATCH": lambda f: f"Der ausgewiesene Umsatzsteuerbetrag ({_amount(f.observed_value)}) "
                                         f"entspricht nicht dem rechnerischen Betrag ({_amount(f.expected_value)}).",
    "FIN_GROSS_AMOUNT_MISMATCH": lambda f: f"Der Bruttobetrag ({_amount(f.observed_value)}) entspricht nicht der "
                                           f"Summe aus Netto und Umsatzsteuer ({_amount(f.expected_value)}).",
    "FIN_LINE_ARITHMETIC_ERROR": lambda f: f"In Position {f.line_number} ergibt Menge × Einzelpreis "
                                           f"{_amount(f.expected_value)}, ausgewiesen sind {_amount(f.observed_value)}.",
    "FIN_LINE_TOTAL_MISMATCH": lambda f: f"Die Summe der Positionen ({_amount(f.expected_value)}) stimmt nicht mit dem "
                                         f"Nettobetrag der Rechnung ({_amount(f.observed_value)}) überein.",
    "FIN_INVOICE_DATE_IN_FUTURE": lambda f: "Das Rechnungsdatum liegt nach dem Eingangsdatum.",
    "FIN_DUE_BEFORE_INVOICE_DATE": lambda f: "Das Fälligkeitsdatum liegt vor dem Rechnungsdatum.",
    "DUP_EXACT_DUPLICATE": lambda f: "Eine Rechnung mit identischer Rechnungsnummer, identischem Datum und Betrag "
                                     "liegt uns bereits vor.",
    "DUP_POTENTIAL_DUPLICATE": lambda f: "Uns liegt bereits eine sehr ähnliche Rechnung vor (gleiche Rechnungsnummer "
                                         "oder gleicher Betrag und gleiches Datum).",
    "PO_REFERENCE_MISSING": lambda f: "Auf der Rechnung ist keine Bestellnummer angegeben.",
    "PO_NOT_FOUND": lambda f: f"Die angegebene Bestellnummer {f.observed_value} ist bei uns nicht bekannt.",
    "PO_SUPPLIER_MISMATCH": lambda f: "Die angegebene Bestellnummer ist Ihrem Unternehmen nicht zugeordnet.",
    "PO_CURRENCY_MISMATCH": lambda f: f"Die Rechnungswährung weicht von der Bestellwährung ({f.expected_value}) ab.",
    "PO_PRICE_VARIANCE": lambda f: f"In Position {f.line_number} weicht der Einzelpreis ({_amount(f.observed_value)}) "
                                   f"vom vereinbarten Bestellpreis ({_amount(f.expected_value)}) ab.",
    "PO_LINE_NOT_ORDERED": lambda f: f"Position {f.line_number} ist in unserer Bestellung nicht enthalten.",
    "PO_AMOUNT_EXHAUSTED": lambda f: "Mit dieser Rechnung wird der Bestellwert überschritten.",
    "GR_MISSING": lambda f: "Zu der berechneten Lieferung liegt uns noch kein Wareneingang vor.",
    "GR_QUANTITY_EXCEEDS_ACCEPTED": lambda f: f"In Position {f.line_number} wurden {f.observed_value} Einheiten "
                                              f"berechnet, angenommen wurden {f.expected_value}.",
}

_FIELD_DE = {"invoice_number": "Rechnungsnummer", "invoice_date": "Rechnungsdatum", "currency": "Währung",
             "net_amount": "Nettobetrag", "vat_amount": "Umsatzsteuerbetrag", "gross_amount": "Bruttobetrag"}

TEMPLATES: dict[EmailTemplate, dict[str, str]] = {
    EmailTemplate.MISSING_PURCHASE_ORDER: {
        "subject": "Rechnung {number} vom {date}: Bestellnummer fehlt oder ist nicht zuordenbar",
        "request": "Bitte teilen Sie uns die korrekte NordWerk-Bestellnummer mit oder senden Sie uns eine "
                   "korrigierte Rechnung mit der richtigen Bestellnummer.",
        "en": "Asks the supplier for the correct NordWerk purchase order number because the invoice quotes none, an "
              "unknown one, or one that is not theirs."},
    EmailTemplate.INCORRECT_INVOICE_AMOUNT: {
        "subject": "Rechnung {number} vom {date}: Abweichung beim Rechnungsbetrag",
        "request": "Bitte prüfen Sie die genannten Punkte und senden Sie uns eine korrigierte Rechnung bzw. eine "
                   "Gutschrift über die Differenz.",
        "en": "Asks the supplier to correct the invoice amount (arithmetic, prices or quantities differ from the "
              "order, the goods receipt or the invoice's own totals)."},
    EmailTemplate.VAT_DISCREPANCY: {
        "subject": "Rechnung {number} vom {date}: Abweichung bei der Umsatzsteuer",
        "request": "Für den Vorsteuerabzug benötigen wir eine ordnungsgemäße Rechnung. Bitte senden Sie uns eine "
                   "korrigierte Rechnung mit dem zutreffenden Steuersatz und Steuerbetrag.",
        "en": "Asks the supplier for a corrected invoice because the VAT rate or VAT amount is wrong (input-tax "
              "deduction requires a correct invoice)."},
    EmailTemplate.MISSING_GOODS_RECEIPT: {
        "subject": "Rechnung {number} vom {date}: Bitte um Liefernachweis",
        "request": "Bitte senden Sie uns den Lieferschein bzw. einen Liefernachweis (Lieferdatum, Lieferscheinnummer, "
                   "Empfänger), damit wir die Lieferung intern zuordnen können.",
        "en": "Asks the supplier for the delivery note or proof of delivery because no goods receipt is posted for "
              "the billed delivery (the warehouse is asked in parallel)."},
    EmailTemplate.DUPLICATE_INVOICE: {
        "subject": "Rechnung {number} vom {date}: Mögliche Doppelberechnung",
        "request": "Bitte bestätigen Sie uns, ob es sich um eine Kopie bzw. Erinnerung einer bereits übermittelten "
                   "Rechnung handelt oder um eine neue, separate Forderung.",
        "en": "Asks the supplier to confirm whether the invoice is a copy of one already received or a separate "
              "claim. Nothing is paid until this is clear."},
    EmailTemplate.INVALID_INVOICE_DETAILS: {
        "subject": "Rechnung {number} vom {date}: Fehlende oder ungültige Rechnungsangaben",
        "request": "Bitte senden Sie uns eine korrigierte Rechnung mit vollständigen und gültigen Angaben "
                   "(§ 14 UStG).",
        "en": "Asks the supplier for a corrected invoice because mandatory details are missing or invalid."},
    EmailTemplate.SUPPLIER_MASTER_DATA_CLARIFICATION: {
        "subject": "Klärung Ihrer Lieferantenstammdaten – Rechnung {number}",
        "request": "Bitte bestätigen Sie uns die korrekten Angaben. Aus Sicherheitsgründen ändern wir Bankverbindungen "
                   "ausschließlich nach telefonischer Rückbestätigung über die uns bereits bekannten Kontaktdaten. "
                   "Bitte senden Sie neue Bankdaten nicht per E-Mail.",
        "en": "Asks the supplier to clarify master data (name, VAT ID or bank details) that differ from NordWerk's "
              "vendor master. Bank-detail changes are only accepted after a call-back to a known contact."},
}
AMOUNT_TEMPLATES = {EmailTemplate.INCORRECT_INVOICE_AMOUNT, EmailTemplate.VAT_DISCREPANCY}


def _draft_id(invoice_key: str, template: EmailTemplate) -> str:
    return "MAIL-" + hashlib.sha256(f"{invoice_key}|{template.value}".encode()).hexdigest()[:12].upper()


def build_drafts(inv: AgentInvoiceInput, findings: list[Finding], decision: Decision, cfg: AgentConfig,
                 supplier: dict | None) -> list[EmailDraft]:
    """Drafts for every supplier-facing finding of a non-approved invoice."""
    if decision is Decision.APPROVE_SIMULATED:
        return []
    grouped: dict[EmailTemplate, list[Finding]] = defaultdict(list)
    for f in findings:
        template = cfg.rule(f.rule).email_template
        if template is not None and f.rule in DE_ISSUES:
            grouped[template].append(f)
    number = inv.invoice_number.text() or "(ohne Nummer)"
    inv_date = _d(inv.invoice_date.text())
    contact = (supplier or {}).get("contact_name")
    greeting = f"Guten Tag {contact}," if contact else "Sehr geehrte Damen und Herren,"
    drafts = []
    for template in EmailTemplate:
        items = grouped.get(template)
        if not items:
            continue
        spec = TEMPLATES[template]
        intro = f"vielen Dank für Ihre Rechnung {number} vom {inv_date}"
        if template in AMOUNT_TEMPLATES and inv.gross_amount.present:
            intro += f" über {_amount(inv.gross_amount.text())} {inv.currency.text() or ''}".rstrip()
        issues = list(dict.fromkeys(DE_ISSUES[f.rule](f) for f in items))
        body = "\n".join([
            greeting, "", intro + ".", "", "Bei der Prüfung ist uns Folgendes aufgefallen:", "",
            *[f"- {i}" for i in issues], "", spec["request"], "",
            "Bis zur Klärung können wir die Rechnung leider nicht zur Zahlung freigeben.", "", SIGNATURE, "",
            DRAFT_FOOTER])
        english = (spec["en"] + " Findings: " + "; ".join(dict.fromkeys(f.title for f in items)) + ". "
                   "Draft only: review and edit before sending; the system never sends e-mail.")
        drafts.append(EmailDraft(
            draft_id=_draft_id(inv.invoice_key, template), invoice_key=inv.invoice_key, template=template.value,
            recipient_name=contact, recipient_email=(supplier or {}).get("contact_email"),
            subject=spec["subject"].format(number=number, date=inv_date), body=body,
            english_explanation=english, finding_ids=[f.finding_id for f in items]))
    return drafts


def contains_unmasked_iban(text: str, ibans: list[str]) -> bool:
    """True if any full IBAN appears in ``text`` (used by tests and as a guard before storing drafts)."""
    squashed = text.replace(" ", "")
    return any(i and len(i) > 8 and i.replace(" ", "") in squashed for i in ibans)


__all__ = ["DE_ISSUES", "TEMPLATES", "build_drafts", "contains_unmasked_iban", "mask_iban"]
