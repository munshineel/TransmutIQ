"""German and English business correspondence templates (fictional).

Each template produces a subject and a body from a context dictionary. Texts are
written as realistic AP correspondence: they mention invoice numbers, dates in
German format (TT.MM.JJJJ), amounts in German notation and PO / delivery-note
references, so a later stage can extract structured events from them. They never
mention ground-truth identifiers or the words "planted"/"ground truth".
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from transmutiq.data_generation.stage1.models import CommunicationCategory as CC


def fmt_date(d: date, lang: str = "de") -> str:
    return d.strftime("%d.%m.%Y") if lang == "de" else d.strftime("%d %b %Y")


def fmt_amount(value: Decimal, currency: str, lang: str = "de") -> str:
    text = f"{value:,.2f}"
    if lang == "de":
        text = text.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{text} {currency}"


_SIG_AP_DE = "Mit freundlichen Grüßen\n{clerk}\nKreditorenbuchhaltung\nNordWerk GmbH · Hafenkante 27 · 28217 Bremen"
_SIG_AP_EN = "Kind regards\n{clerk}\nAccounts Payable\nNordWerk GmbH · Hafenkante 27 · 28217 Bremen · Germany"
_SIG_SUP_DE = "Mit freundlichen Grüßen\n{contact}\n{supplier}"
_SIG_SUP_EN = "Best regards\n{contact}\n{supplier}"

# scenario -> lang -> (category, subject template, body template)
TEMPLATES: dict[str, dict[str, tuple[CC, str, str]]] = {
    "submission": {
        "de": (CC.INVOICE_SUBMISSION, "Rechnung {number} – {supplier}",
               "Sehr geehrte Damen und Herren,\n\nanbei erhalten Sie unsere Rechnung Nr. {number} vom {invoice_date} "
               "über {amount}.{po_sentence_de}\n\nBitte überweisen Sie den Betrag gemäß den vereinbarten "
               "Zahlungsbedingungen ({terms_de}).\n\n" + _SIG_SUP_DE),
        "en": (CC.INVOICE_SUBMISSION, "Invoice {number} – {supplier}",
               "Dear Sir or Madam,\n\nplease find attached our invoice no. {number} dated {invoice_date_en} "
               "for {amount_en}.{po_sentence_en}\n\nPayment terms: {terms_en}.\n\n" + _SIG_SUP_EN),
    },
    "submission_copy": {
        "de": (CC.INVOICE_SUBMISSION, "Zahlungserinnerung – Rechnungskopie {number}",
               "Sehr geehrte Damen und Herren,\n\nleider konnten wir zu unserer Rechnung {number} noch keinen "
               "Zahlungseingang feststellen. Zur Sicherheit senden wir Ihnen die Rechnung erneut als Kopie "
               "(Betrag {amount}).\n\n" + _SIG_SUP_DE),
        "en": (CC.INVOICE_SUBMISSION, "Payment reminder – copy of invoice {number}",
               "Dear Sir or Madam,\n\nwe have not yet received payment for invoice {number}. For your convenience "
               "we are resending a copy of the invoice (amount {amount_en}).\n\n" + _SIG_SUP_EN),
    },
    "missing_po_request": {
        "de": (CC.MISSING_PO_CLARIFICATION, "Ihre Rechnung {number}: fehlende Bestellnummer",
               "Sehr geehrte(r) {contact},\n\nIhre Rechnung {number} vom {invoice_date} über {amount} enthält keine "
               "gültige Bestellnummer. Gemäß unserer Einkaufsrichtlinie können wir Rechnungen nur mit Bezug auf "
               "eine NordWerk-Bestellung (45xxxxxxxx) bearbeiten. Bitte teilen Sie uns die Bestellnummer und den "
               "Besteller mit.\n\n" + _SIG_AP_DE),
        "en": (CC.MISSING_PO_CLARIFICATION, "Your invoice {number}: purchase order number missing",
               "Dear {contact},\n\nyour invoice {number} dated {invoice_date_en} for {amount_en} does not show a "
               "valid NordWerk purchase order number. Under our purchasing policy we can only process invoices "
               "that refer to a purchase order (45xxxxxxxx). Please send us the PO number and the name of the "
               "person who placed the order.\n\n" + _SIG_AP_EN),
    },
    "missing_po_reply": {
        "de": (CC.MISSING_PO_CLARIFICATION, "AW: Ihre Rechnung {number}: fehlende Bestellnummer",
               "Guten Tag {clerk},\n\ndie Lieferung wurde telefonisch durch Ihre Abteilung {department} bestellt. "
               "Eine schriftliche Bestellung liegt uns nicht vor. Bitte klären Sie dies intern.\n\n" + _SIG_SUP_DE),
        "en": (CC.MISSING_PO_CLARIFICATION, "RE: Your invoice {number}: purchase order number missing",
               "Hello {clerk},\n\nthe goods were ordered by phone by your {department} team; we did not receive a "
               "written purchase order. Kindly clarify internally.\n\n" + _SIG_SUP_EN),
    },
    "reference_query": {
        "de": (CC.MISSING_PO_CLARIFICATION, "Rechnung {number}: Bestellnummer {po_ref} nicht zuordenbar",
               "Sehr geehrte(r) {contact},\n\ndie auf Ihrer Rechnung {number} angegebene Bestellnummer {po_ref} "
               "können wir Ihrem Unternehmen nicht zuordnen. Bitte prüfen Sie die Angabe und nennen Sie uns die "
               "korrekte Bestellnummer.\n\n" + _SIG_AP_DE),
        "en": (CC.MISSING_PO_CLARIFICATION, "Invoice {number}: PO number {po_ref} cannot be matched",
               "Dear {contact},\n\nwe are unable to match the purchase order number {po_ref} quoted on your invoice "
               "{number} to your company. Please check and send us the correct PO number.\n\n" + _SIG_AP_EN),
    },
    "reference_reply": {
        "de": (CC.MISSING_PO_CLARIFICATION, "AW: Rechnung {number}: Bestellnummer {po_ref} nicht zuordenbar",
               "Guten Tag {clerk},\n\nentschuldigen Sie bitte den Fehler. Die richtige Bestellnummer lautet "
               "{true_po}.\n\n" + _SIG_SUP_DE),
        "en": (CC.MISSING_PO_CLARIFICATION, "RE: Invoice {number}: PO number {po_ref} cannot be matched",
               "Hello {clerk},\n\napologies for the mistake. The correct purchase order number is {true_po}.\n\n"
               + _SIG_SUP_EN),
    },
    "vat_query": {
        "de": (CC.VAT_DISCREPANCY, "Umsatzsteuer auf Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\nbei der Prüfung Ihrer Rechnung {number} vom {invoice_date} ist uns "
               "aufgefallen, dass die ausgewiesene Umsatzsteuer ({vat_text}) nicht korrekt ist. Bitte senden Sie "
               "uns eine Gutschrift und eine korrigierte Rechnung.\n\n" + _SIG_AP_DE),
        "en": (CC.VAT_DISCREPANCY, "VAT on invoice {number}",
               "Dear {contact},\n\nwhile checking your invoice {number} dated {invoice_date_en} we noticed that the "
               "VAT shown ({vat_text}) is not correct. Please issue a credit note and a corrected invoice.\n\n"
               + _SIG_AP_EN),
    },
    "amount_query": {
        "de": (CC.AMOUNT_DISCREPANCY, "Rechnung {number}: Abweichung zur Bestellung {po_ref}",
               "Sehr geehrte(r) {contact},\n\nIhre Rechnung {number} vom {invoice_date} über {amount} weicht von "
               "unserer Bestellung {po_ref} bzw. dem Wareneingang ab ({detail_de}). Bitte prüfen Sie die Rechnung "
               "und senden Sie uns ggf. eine Gutschrift.\n\n" + _SIG_AP_DE),
        "en": (CC.AMOUNT_DISCREPANCY, "Invoice {number}: discrepancy against PO {po_ref}",
               "Dear {contact},\n\nyour invoice {number} dated {invoice_date_en} for {amount_en} does not agree with "
               "our purchase order {po_ref} or the goods receipt ({detail_en}). Please review it and send a credit "
               "note if applicable.\n\n" + _SIG_AP_EN),
    },
    "correction_reply": {
        "de": (CC.GENERAL_CLARIFICATION, "AW: Rechnung {number}",
               "Guten Tag {clerk},\n\nvielen Dank für den Hinweis. Anbei erhalten Sie die Gutschrift sowie die "
               "korrigierte Rechnung.\n\n" + _SIG_SUP_DE),
        "en": (CC.GENERAL_CLARIFICATION, "RE: Invoice {number}",
               "Hello {clerk},\n\nthank you for pointing this out. Please find attached the credit note and the "
               "corrected invoice.\n\n" + _SIG_SUP_EN),
    },
    "bank_query": {
        "de": (CC.BANK_DETAILS_QUERY, "Bankverbindung auf Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\ndie auf Ihrer Rechnung {number} angegebene Bankverbindung "
               "({iban_printed}) können wir nicht verarbeiten bzw. sie weicht von den uns vorliegenden Daten ab. "
               "Bitte bestätigen Sie Ihre Bankverbindung schriftlich auf Ihrem Briefpapier.\n\n" + _SIG_AP_DE),
        "en": (CC.BANK_DETAILS_QUERY, "Bank details on invoice {number}",
               "Dear {contact},\n\nwe cannot process the bank details shown on invoice {number} ({iban_printed}), "
               "or they differ from the details on file. Please confirm your bank account in writing on company "
               "letterhead.\n\n" + _SIG_AP_EN),
    },
    "supplier_data_query": {
        "de": (CC.GENERAL_CLARIFICATION, "Rechnung {number}: abweichende Firmenangaben",
               "Sehr geehrte(r) {contact},\n\ndie Angaben auf Ihrer Rechnung {number} (Firma bzw. USt-IdNr.) "
               "stimmen nicht mit unseren Stammdaten überein. Bitte prüfen Sie dies und senden Sie uns ggf. eine "
               "korrigierte Rechnung.\n\n" + _SIG_AP_DE),
        "en": (CC.GENERAL_CLARIFICATION, "Invoice {number}: company details differ",
               "Dear {contact},\n\nthe company details on invoice {number} (name or VAT ID) do not match our "
               "supplier records. Please check and send a corrected invoice if necessary.\n\n" + _SIG_AP_EN),
    },
    "general_query": {
        "de": (CC.GENERAL_CLARIFICATION, "Rückfrage zu Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\nzu Ihrer Rechnung {number} vom {invoice_date} haben wir eine "
               "Rückfrage zu den abgerechneten Positionen. Bitte senden Sie uns den zugehörigen Leistungsnachweis "
               "bzw. Lieferschein.\n\n" + _SIG_AP_DE),
        "en": (CC.GENERAL_CLARIFICATION, "Question regarding invoice {number}",
               "Dear {contact},\n\nwe have a question about the items billed on invoice {number} dated "
               "{invoice_date_en}. Please send us the related proof of service or delivery note.\n\n" + _SIG_AP_EN),
    },
    "general_reply": {
        "de": (CC.GENERAL_CLARIFICATION, "AW: Rückfrage zu Rechnung {number}",
               "Guten Tag {clerk},\n\nanbei der gewünschte Nachweis. Die Rechnung ist aus unserer Sicht korrekt."
               "\n\n" + _SIG_SUP_DE),
        "en": (CC.GENERAL_CLARIFICATION, "RE: Question regarding invoice {number}",
               "Hello {clerk},\n\nplease find the requested document attached. From our side the invoice is "
               "correct.\n\n" + _SIG_SUP_EN),
    },
    "missing_gr_internal": {
        "de": (CC.MISSING_GOODS_RECEIPT, "Fehlender Wareneingang zu Bestellung {po_ref}",
               "Hallo {recipient_first},\n\nzur Rechnung {number} von {supplier} (Lieferschein {delivery_note}) "
               "finde ich im System keinen Wareneingang zur Bestellung {po_ref}. Kannst du bitte prüfen, ob die "
               "Ware angekommen ist, und den Wareneingang buchen bzw. bestätigen?\n\nDanke und Gruß\n{clerk}"),
    },
    "missing_gr_reply": {
        "de": (CC.MISSING_GOODS_RECEIPT, "AW: Fehlender Wareneingang zu Bestellung {po_ref}",
               "Hallo {clerk},\n\ndie Lieferung mit Lieferschein {delivery_note} ist laut Lagerbuch angekommen, "
               "wurde aber nicht im System gebucht. Ich bestätige die Ware hiermit; die Freigabe bitte über den "
               "Besteller einholen.\n\nGruß\n{sender_name}"),
    },
    "duplicate_notice": {
        "de": (CC.DUPLICATE_INVOICE_NOTIFICATION, "Doppelt eingereichte Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\ndie Rechnung {number} über {amount} liegt uns bereits vor und befindet "
               "sich in Bearbeitung bzw. wurde bereits bezahlt. Die erneut eingereichte Rechnung haben wir daher "
               "storniert und nicht zur Zahlung freigegeben.\n\n" + _SIG_AP_DE),
        "en": (CC.DUPLICATE_INVOICE_NOTIFICATION, "Duplicate submission of invoice {number}",
               "Dear {contact},\n\ninvoice {number} for {amount_en} has already been received and is being processed "
               "or has already been paid. We have therefore cancelled the resubmitted copy and will not pay it "
               "twice.\n\n" + _SIG_AP_EN),
    },
    "approval_reminder": {
        "de": (CC.APPROVAL_REMINDER, "Erinnerung: Freigabe Rechnung {number} ({supplier})",
               "Hallo {recipient_first},\n\nim Freigabe-Workflow wartet seit dem {assigned_date} die Rechnung "
               "{number} von {supplier} über {amount} (Kostenstelle {cost_center}) auf deine Freigabe. Bitte gib "
               "sie zeitnah frei, damit wir das Zahlungsziel ({due_date}) einhalten können.\n\nDanke und Gruß\n{clerk}"),
    },
    "approval_escalation": {
        "de": (CC.APPROVAL_REMINDER, "Eskalation: offene Freigabe Rechnung {number}",
               "Hallo {recipient_first},\n\ndie Rechnung {number} von {supplier} über {amount} wartet seit dem "
               "{assigned_date} auf die Freigabe durch {approver}. Trotz Erinnerung ist keine Entscheidung erfolgt. "
               "Ich habe die Freigabe daher an dich weitergeleitet.\n\nGruß\n{clerk}"),
    },
    "payment_status_enquiry": {
        "de": (CC.PAYMENT_STATUS_ENQUIRY, "Anfrage Zahlungsstatus{subject_ref_de}",
               "Sehr geehrte Damen und Herren,\n\nkönnen Sie uns bitte mitteilen, wann mit der Zahlung unserer "
               "Rechnung {number} vom {invoice_date} über {amount} zu rechnen ist?\n\n" + _SIG_SUP_DE),
        "en": (CC.PAYMENT_STATUS_ENQUIRY, "Payment status enquiry{subject_ref_en}",
               "Dear Sir or Madam,\n\ncould you please let us know when we can expect payment of our invoice "
               "{number} dated {invoice_date_en} for {amount_en}?\n\n" + _SIG_SUP_EN),
    },
    "payment_status_reply": {
        "de": (CC.PAYMENT_STATUS_ENQUIRY, "AW: Anfrage Zahlungsstatus Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\nIhre Rechnung {number} befindet sich derzeit in Bearbeitung "
               "({status_de}). Wir melden uns, sobald die Zahlung angewiesen ist.\n\n" + _SIG_AP_DE),
        "en": (CC.PAYMENT_STATUS_ENQUIRY, "RE: Payment status enquiry invoice {number}",
               "Dear {contact},\n\nyour invoice {number} is currently being processed ({status_en}). We will let "
               "you know as soon as payment has been released.\n\n" + _SIG_AP_EN),
    },
    "overdue_enquiry": {
        "de": (CC.OVERDUE_PAYMENT_ENQUIRY, "Zahlungserinnerung{subject_ref_de}",
               "Sehr geehrte Damen und Herren,\n\nsicherlich ist es Ihrer Aufmerksamkeit entgangen, dass unsere "
               "Rechnung {number} vom {invoice_date} über {amount} am {due_date} fällig war. Wir bitten um Ausgleich "
               "innerhalb der nächsten 7 Tage.\n\n" + _SIG_SUP_DE),
        "en": (CC.OVERDUE_PAYMENT_ENQUIRY, "Overdue payment reminder{subject_ref_en}",
               "Dear Sir or Madam,\n\nour invoice {number} dated {invoice_date_en} for {amount_en} was due on "
               "{due_date_en} and remains unpaid. Kindly arrange payment within the next 7 days.\n\n" + _SIG_SUP_EN),
    },
    "master_data_address": {
        "de": (CC.MASTER_DATA_UPDATE, "Änderung unserer Firmenanschrift",
               "Sehr geehrte Damen und Herren,\n\nbitte beachten Sie, dass sich unsere Anschrift geändert hat. Ab "
               "sofort lautet sie: {new_address}. Bankverbindung und USt-IdNr. bleiben unverändert.\n\n"
               + _SIG_SUP_DE),
        "en": (CC.MASTER_DATA_UPDATE, "Change of company address",
               "Dear Sir or Madam,\n\nplease note our new company address: {new_address}. Bank details and VAT ID "
               "remain unchanged.\n\n" + _SIG_SUP_EN),
    },
    "master_data_bank": {
        "de": (CC.MASTER_DATA_UPDATE, "Neue Bankverbindung – bitte Stammdaten aktualisieren",
               "Sehr geehrte Damen und Herren,\n\naufgrund einer Umstellung unserer Hausbank bitten wir Sie, "
               "zukünftige Zahlungen ausschließlich auf folgendes Konto zu leisten:\nIBAN: {new_iban}\n"
               "Bitte aktualisieren Sie Ihre Stammdaten umgehend.\n\n" + _SIG_SUP_DE),
        "en": (CC.MASTER_DATA_UPDATE, "New bank details – please update your records",
               "Dear Sir or Madam,\n\ndue to a change of our bank, please make all future payments exclusively to "
               "the following account:\nIBAN: {new_iban}\nPlease update your vendor records immediately.\n\n"
               + _SIG_SUP_EN),
    },
    "payment_returned": {
        "de": (CC.BANK_DETAILS_QUERY, "Rücküberweisung Zahlung zu Rechnung {number}",
               "Sehr geehrte(r) {contact},\n\nunsere Zahlung zu Ihrer Rechnung {number} wurde von der Bank mit dem "
               "Hinweis 'Konto ungültig' zurückgegeben. Bitte bestätigen Sie uns Ihre aktuelle Bankverbindung "
               "schriftlich.\n\n" + _SIG_AP_DE),
        "en": (CC.BANK_DETAILS_QUERY, "Payment for invoice {number} returned by the bank",
               "Dear {contact},\n\nour payment for invoice {number} was returned by the bank with the reason "
               "'invalid account'. Please confirm your current bank details in writing.\n\n" + _SIG_AP_EN),
    },
}


def render(scenario: str, lang: str, ctx: dict[str, object]) -> tuple[CC, str, str]:
    variants = TEMPLATES[scenario]
    category, subject, body = variants.get(lang) or variants["de"]
    return category, subject.format(**ctx), body.format(**ctx)
