"""Deterministic German/English answers built only from :class:`RoutedResult` facts.

Every sentence is filled from retrieved rows. Missing values are said to be unavailable, Stage 6 outcomes are
labelled as simulated recommendations, the reference date is stated for date-dependent answers, and amounts in
different currencies are never added together. The optional LLM may only rephrase this text, and its rephrasing is
rejected unless every number, date and identifier in it also occurs here (see :mod:`llm_assist`).
"""

from __future__ import annotations

from typing import Any

from transmutiq.chatbot import vocabulary as V
from transmutiq.chatbot.language import format_amount, format_date, format_hours_as_days, format_month, format_number
from transmutiq.chatbot.query_router import PaymentState, RoutedResult
from transmutiq.chatbot.schemas import Intent, Language, ResponseKind

DE, EN = Language.DE, Language.EN


def _t(lang: Language, de: str, en: str) -> str:
    return de if lang is DE else en


def _days(n: int | None, lang: Language) -> str:
    if n is None:
        return "—"
    if lang is DE:
        return f"{n} Tag" if n == 1 else f"{n} Tage"
    return f"{n} day" if n == 1 else f"{n} days"


def _inv_name(inv: dict[str, Any], lang: Language) -> str:
    return _t(lang, f"Rechnung {inv['invoice_number']} ({inv['invoice_id']}) von {inv['supplier_name']}",
              f"Invoice {inv['invoice_number']} ({inv['invoice_id']}) from {inv['supplier_name']}")


def _period(facts: dict[str, Any], lang: Language) -> str:
    f, t = facts.get("date_from"), facts.get("date_to")
    if not f or not t:
        return ""
    if f.day == 1 and f.month == t.month and f.year == t.year:
        return _t(lang, f" (Rechnungsdatum im {format_month(f.year, f.month, lang)})",
                  f" (invoice date in {format_month(f.year, f.month, lang)})")
    return _t(lang, f" (Rechnungsdatum {format_date(f, lang)} bis {format_date(t, lang)})",
              f" (invoice date {format_date(f, lang)} to {format_date(t, lang)})")


def _ref_note(facts: dict[str, Any], lang: Language) -> str:
    ref = facts.get("reference_date")
    if not ref:
        return ""
    return _t(lang, f"Stichtag: {format_date(ref, lang)}.", f"Reference date: {format_date(ref, lang)}.")


SIMULATED_NOTE = {
    DE: "Hinweis: Die Agentenentscheidung ist eine simulierte Empfehlung des TransmutIQ-Ausnahmeagenten — keine echte "
        "Freigabe oder Ablehnung; es wurde nichts bezahlt oder versendet.",
    EN: "Note: the agent decision is a simulated recommendation of the TransmutIQ exception agent — not a real "
        "approval or rejection; nothing was paid or sent.",
}


# ---------------------------------------------------------------------------
# Payment sentences
# ---------------------------------------------------------------------------
def payment_sentence(ps: PaymentState, lang: Language, reference: Any = None) -> str:
    due = format_date(ps.due_date, lang) if ps.due_date else None
    if ps.category == "paid":
        when = format_date(ps.payment_date, lang) if ps.payment_date else None
        s = _t(lang, f"Die Rechnung wurde am {when} bezahlt." if when else "Die Rechnung ist als bezahlt erfasst; "
               "ein Zahlungsdatum ist nicht hinterlegt.",
               f"The invoice was paid on {when}." if when else "The invoice is recorded as paid; no payment date is "
               "recorded.")
        if ps.days_paid_after_due and ps.days_paid_after_due > 0:
            s += _t(lang, f" Das war {_days(ps.days_paid_after_due, lang)} nach Fälligkeit ({due}).",
                    f" That was {_days(ps.days_paid_after_due, lang)} after the due date ({due}).")
        return s
    if ps.category == "not_payable":
        return _t(lang, "Die Rechnung ist im operativen System als abgelehnt bzw. nicht zahlbar erfasst; es ist keine "
                  "Zahlung vorgesehen.", "The invoice is recorded as rejected / not payable in the operational "
                  "system; no payment is planned.")
    overdue = ""
    if ps.overdue and ps.days_overdue:
        overdue = _t(lang, f" Sie ist seit {ps.days_overdue} {'Tag' if ps.days_overdue == 1 else 'Tagen'} "
                     f"überfällig (fällig am {due}).", f" It is {_days(ps.days_overdue, lang)} overdue (due on {due}).")
    if ps.category == "scheduled":
        if ps.scheduled_date:
            run = f" ({ps.payment_run_id})" if ps.payment_run_id else ""
            s = _t(lang, f"Die Zahlung ist in einem Zahllauf{run} für den {format_date(ps.scheduled_date, lang)} "
                   "eingeplant, aber noch nicht ausgeführt. Das ist ein geplanter Termin, keine Zahlungsbestätigung.",
                   f"Payment is scheduled in a payment run{run} for {format_date(ps.scheduled_date, lang)} but has "
                   "not been executed yet. This is a planned date, not a payment confirmation.")
            if reference is not None and ps.scheduled_date < reference:
                s += _t(lang, " Der geplante Termin liegt vor dem Stichtag; eine Ausführung ist bisher nicht erfasst.",
                        " The planned date is before the reference date; no execution has been recorded so far.")
        else:
            s = _t(lang, "Die Rechnung ist zur Zahlung eingeplant, aber es ist kein geplantes Ausführungsdatum "
                   "hinterlegt. Das Fälligkeitsdatum" + (f" ({due})" if due else "") + " ist kein Zahlungsdatum.",
                   "The invoice is scheduled for payment, but no planned execution date is recorded. The due date"
                   + (f" ({due})" if due else "") + " is not a payment date.")
            if ps.last_payment_record_status == "returned":
                s += _t(lang, " Die letzte Zahlung zu dieser Rechnung wurde zurückgebucht.",
                        " The last payment for this invoice was returned.")
        return s + overdue
    if ps.category == "payment_failed":
        return _t(lang, "Die Zahlung ist fehlgeschlagen (zurückgebucht); die Rechnung ist noch nicht bezahlt.",
                  "The payment failed (it was returned); the invoice is not paid yet.") + overdue
    if ps.category == "overdue":
        return _t(lang, "Die Rechnung ist noch nicht bezahlt.", "The invoice has not been paid yet.") + overdue + \
            _t(lang, " Ein Zahlungstermin ist nicht hinterlegt.", " No payment date is scheduled.")
    if ps.category == "not_yet_paid":
        return _t(lang, f"Die Rechnung ist noch nicht bezahlt und am {due} fällig. Ein Zahlungstermin ist noch nicht "
                  "hinterlegt — das Fälligkeitsdatum ist kein zugesagtes Zahlungsdatum.",
                  f"The invoice has not been paid yet and is due on {due}. No payment date is scheduled yet — the "
                  "due date is not a promised payment date.")
    return _t(lang, "Zahlungsinformationen sind für diese Rechnung nicht verfügbar.",
              "Payment information is not available for this invoice.")


# ---------------------------------------------------------------------------
# Invoice answers
# ---------------------------------------------------------------------------
def _status_lines(f: dict[str, Any], lang: Language) -> list[str]:
    inv = f["invoice"]
    lines = [_t(lang,
                f"{_inv_name(inv, lang)}, Rechnungsdatum {format_date(inv['invoice_date'], lang)}, Betrag "
                f"{format_amount(inv['gross_amount'], inv['currency'], lang)} brutto.",
                f"{_inv_name(inv, lang)}, invoice date {format_date(inv['invoice_date'], lang)}, amount "
                f"{format_amount(inv['gross_amount'], inv['currency'], lang)} gross.")]
    if inv.get("received_date"):
        lines.append(_t(lang, f"Eingegangen am {format_date(inv['received_date'], lang)}.",
                        f"Received on {format_date(inv['received_date'], lang)}."))
    lines.append(_t(lang,
                    f"Bearbeitungsstatus: {V.label(V.PROCESSING_STATUS, inv['processing_status'], lang)}; "
                    f"Genehmigung: {V.label(V.APPROVAL_STATUS, inv['approval_status'], lang)}.",
                    f"Processing status: {V.label(V.PROCESSING_STATUS, inv['processing_status'], lang)}; "
                    f"approval: {V.label(V.APPROVAL_STATUS, inv['approval_status'], lang)}."))
    pending = [a for a in f.get("approvals", []) if a.get("is_pending")]
    for a in pending[:2]:
        dep = V.department(a, lang)
        who = V.label(V.ROLE, a.get("approval_role"), lang) + (f", {dep}" if dep else "")
        lines.append(_t(lang, f"Sie wartet seit {format_date(a['assigned_at'], lang)} auf die Genehmigung durch {who}.",
                        f"It has been awaiting approval by {who} since {format_date(a['assigned_at'], lang)}."))
    if inv.get("hold_reason"):
        lines.append(_t(lang, f"Haltegrund im System: {V.label(V.HOLD_REASON, inv['hold_reason'], lang)}.",
                        f"Hold reason recorded: {V.label(V.HOLD_REASON, inv['hold_reason'], lang)}."))
    ev = f.get("latest_event")
    if ev:
        dep = V.department(ev, lang)
        lines.append(_t(lang, f"Letzte erfasste Aktivität: {V.label(V.ACTIVITY, ev['activity'], lang)} am "
                        f"{format_date(ev['event_timestamp'], lang)}" + (f" ({dep})." if dep else "."),
                        f"Latest recorded activity: {V.label(V.ACTIVITY, ev['activity'], lang)} on "
                        f"{format_date(ev['event_timestamp'], lang)}" + (f" ({dep})." if dep else ".")))
    else:
        lines.append(_t(lang, "Eine Prozessaktivität ist nicht erfasst.", "No process activity is recorded."))
    lines.append(payment_sentence(f["payment_state"], lang, f.get("reference_date")))
    return lines


def _agent_lines(f: dict[str, Any], lang: Language, *, detailed: bool) -> list[str]:
    a = f.get("assessment")
    if not a:
        return [_t(lang, "Eine Bewertung durch den Ausnahmeagenten (Stufe 6) ist nicht verfügbar.",
                   "An exception-agent assessment (Stage 6) is not available.")]
    lines = [_t(lang, f"Ausnahmeagent: {V.label(V.DECISION, a['decision'], lang)} (Risikowert {a['risk_score']}/100, "
                f"{a['finding_count']} Befund(e), davon {a['critical_finding_count']} kritisch).",
                f"Exception agent: {V.label(V.DECISION, a['decision'], lang)} (risk score {a['risk_score']}/100, "
                f"{a['finding_count']} finding(s), {a['critical_finding_count']} critical).")]
    findings = [x for x in f.get("findings", []) if detailed or x.get("blocks_approval") or x.get("critical_control")]
    for x in findings[: 5 if detailed else 3]:
        group = V.label(V.CHECK_GROUP, x["check_name"], lang)
        sev = V.label(V.SEVERITY, x["severity"], lang)
        lines.append(f"• {group} [{sev}] {x['rule']}: {x['title']}.")
        if detailed and x.get("recommended_action"):
            lines.append(_t(lang, f"  Empfohlene Maßnahme: {x['recommended_action']}",
                            f"  Recommended action: {x['recommended_action']}"))
    review = f.get("review")
    if review:
        if review.get("human_decision"):
            lines.append(_t(lang, f"Menschliche Prüfung: Entscheidung {review['human_decision']} am "
                            f"{format_date(review['reviewed_at'], lang)} (simuliert).",
                            f"Human review: decision {review['human_decision']} on "
                            f"{format_date(review['reviewed_at'], lang)} (simulated)."))
        else:
            lines.append(_t(lang, f"{V.label(V.REVIEW_STATUS, review['status'], lang)} (Priorität "
                            f"{V.label(V.PRIORITY, review['priority'], lang)}).",
                            f"{V.label(V.REVIEW_STATUS, review['status'], lang).capitalize()} (priority "
                            f"{V.label(V.PRIORITY, review['priority'], lang)})."))
    drafts = f.get("email_drafts") or []
    if drafts:
        kinds = ", ".join(V.label(V.EMAIL_TEMPLATE, d["template"], lang) for d in drafts)
        lines.append(_t(lang, f"Eine Klärung mit dem Lieferanten ist vorgesehen: E-Mail-Entwurf ({kinds}) liegt vor, "
                        "wurde aber nicht versendet.",
                        f"Supplier clarification is suggested: an e-mail draft ({kinds}) exists but was not sent."))
    elif detailed and a["decision"] != "APPROVE_SIMULATED":
        lines.append(_t(lang, "Ein Lieferanten-E-Mail-Entwurf liegt nicht vor.", "No supplier e-mail draft exists."))
    return lines


def _render_invoice(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    inv, ps = f["invoice"], f["payment_state"]
    if r.intent in (Intent.PAYMENT_STATUS, Intent.INVOICE_PAYMENT_DATE):
        head = _inv_name(inv, lang) + ":"
        return "\n".join([head, payment_sentence(ps, lang, f.get("reference_date")), _ref_note(f, lang)])
    if r.intent is Intent.INVOICE_BLOCK_REASON:
        lines = [_inv_name(inv, lang) + ":"]
        blocked = []
        if inv.get("hold_reason") or inv.get("processing_status") == "on_hold":
            blocked.append(_t(lang, "Die Rechnung ist im operativen System angehalten"
                              + (f" (Grund: {V.label(V.HOLD_REASON, inv['hold_reason'], lang)})."
                                 if inv.get("hold_reason") else "; ein Grund ist nicht erfasst."),
                              "The invoice is on hold in the operational system"
                              + (f" (reason: {V.label(V.HOLD_REASON, inv['hold_reason'], lang)})."
                                 if inv.get("hold_reason") else "; no reason is recorded.")))
        if inv.get("processing_status") == "rejected" or inv.get("approval_status") == "rejected":
            blocked.append(_t(lang, "Die Rechnung ist im operativen System als abgelehnt erfasst.",
                              "The invoice is recorded as rejected in the operational system."))
        if ps.category == "payment_failed":
            blocked.append(payment_sentence(ps, lang, f.get("reference_date")))
        if inv.get("approval_status") == "pending":
            blocked.append(_t(lang, "Die Genehmigung ist noch ausstehend.", "Approval is still pending."))
        if f.get("asked_rejected") and not (inv.get("processing_status") == "rejected"
                                           or inv.get("approval_status") == "rejected"):
            blocked.append(_t(lang, "Die Rechnung ist im operativen System nicht als abgelehnt erfasst.",
                              "The invoice is not recorded as rejected in the operational system."))
        if not blocked:
            blocked.append(_t(lang, "Im operativen System ist keine Sperre und kein Haltegrund erfasst "
                              f"(Status: {V.label(V.PROCESSING_STATUS, inv['processing_status'], lang)}).",
                              "No block or hold reason is recorded in the operational system "
                              f"(status: {V.label(V.PROCESSING_STATUS, inv['processing_status'], lang)})."))
        lines += blocked
        lines += _agent_lines(f, lang, detailed=True)
        if f.get("assessment"):
            lines.append(SIMULATED_NOTE[lang])
        return "\n".join(lines)
    lines = _status_lines(f, lang)
    if r.intent is Intent.INVOICE_LOOKUP:
        lines.append(_t(lang, f"Nettobetrag {format_amount(inv['net_amount'], inv['currency'], lang)}, USt "
                        f"{format_amount(inv['vat_amount'], inv['currency'], lang)}; Bestellreferenz "
                        f"{inv.get('po_reference') or 'nicht angegeben'}.",
                        f"Net {format_amount(inv['net_amount'], inv['currency'], lang)}, VAT "
                        f"{format_amount(inv['vat_amount'], inv['currency'], lang)}; PO reference "
                        f"{inv.get('po_reference') or 'not given'}."))
    lines += _agent_lines(f, lang, detailed=False)
    if f.get("assessment"):
        lines.append(SIMULATED_NOTE[lang])
    lines.append(_ref_note(f, lang))
    return "\n".join(x for x in lines if x)


# ---------------------------------------------------------------------------
# Supplier answers
# ---------------------------------------------------------------------------
def _render_supplier(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    s = f["supplier"]
    lines = [_t(lang, f"Lieferant {s['supplier_name']} ({s['supplier_id']}), {s['supplier_country']}, Kategorie "
                f"{s['supplier_category']}, Status {s['supplier_status']}, Risikoklasse {s['risk_class']}, "
                f"Zahlungsziel {s['payment_terms_days']} Tage.",
                f"Supplier {s['supplier_name']} ({s['supplier_id']}), {s['supplier_country']}, category "
                f"{s['supplier_category']}, status {s['supplier_status']}, risk class {s['risk_class']}, "
                f"payment terms {s['payment_terms_days']} days.")]
    if s.get("payment_block"):
        lines.append(_t(lang, "Im Stammsatz ist eine Zahlungssperre gesetzt.", "A payment block is set in the master "
                        "record."))
    if s.get("master_data_incomplete"):
        lines.append(_t(lang, "Die Stammdaten sind unvollständig.", "The master data is incomplete."))
    if not f["performance"]:
        lines.append(_t(lang, "Für diesen Lieferanten sind keine Rechnungen erfasst.",
                        "No invoices are recorded for this supplier."))
    for p in f["performance"]:
        cur = p["currency"]
        lines.append(_t(lang,
                        f"Rechnungen ({cur}): {p['invoice_count']} über {format_amount(p['total_gross_amount'], cur, lang)}; "
                        f"bezahlt {p['paid_invoice_count']}, davon {p['paid_late_count']} verspätet; Rechnungen mit "
                        f"Datenqualitäts-Ausnahmen: {p['exception_invoice_count']}.",
                        f"Invoices ({cur}): {p['invoice_count']} totalling {format_amount(p['total_gross_amount'], cur, lang)}; "
                        f"paid {p['paid_invoice_count']}, of which {p['paid_late_count']} late; invoices with "
                        f"data-quality exceptions: {p['exception_invoice_count']}."))
        if p.get("avg_days_paid_after_due") is not None:
            lines.append(_t(lang, f"Durchschnittlich bezahlt {format_number(p['avg_days_paid_after_due'], lang, 1)} Tage "
                            "nach Fälligkeit (negativ = vor Fälligkeit).",
                            f"Paid on average {format_number(p['avg_days_paid_after_due'], lang, 1)} days after the due "
                            "date (negative = before)."))
    if f["open"]:
        for o in f["open"]:
            cur = o["currency"]
            lines.append(_t(lang, f"Offen: {o['open_invoices']} Rechnung(en) über "
                            f"{format_amount(o['open_amount'], cur, lang)}, davon {o['overdue_invoices']} überfällig.",
                            f"Open: {o['open_invoices']} invoice(s) totalling {format_amount(o['open_amount'], cur, lang)}, "
                            f"{o['overdue_invoices']} overdue."))
    else:
        lines.append(_t(lang, "Keine offenen Rechnungen.", "No open invoices."))
    if f["decisions"]:
        parts = ", ".join(f"{V.label(V.DECISION, d['decision'], lang)}: {d['invoices']}" for d in f["decisions"])
        lines.append(_t(lang, f"Ausnahmeagent (simuliert): {parts}.", f"Exception agent (simulated): {parts}."))
    lines.append(_ref_note(f, lang))
    return "\n".join(x for x in lines if x)


# ---------------------------------------------------------------------------
# Lists and summaries
# ---------------------------------------------------------------------------
def _render_overdue(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    if not f["summary"]:
        return _t(lang, "Es gibt keine überfälligen Rechnungen. ", "There are no overdue invoices. ") + _ref_note(f, lang)
    totals = "; ".join(format_amount(s["gross_amount"], s["currency"], lang) for s in f["summary"])
    n = sum(s["invoices"] for s in f["summary"])
    lines = [_t(lang, f"{n} Rechnung(en) sind überfällig (unbezahlt, nicht abgelehnt, Fälligkeit überschritten), zusammen {totals} "
                "brutto (Währungen getrennt).",
                f"{n} invoice(s) are overdue (unpaid, not rejected, past the due date), totalling {totals} gross "
                "(currencies kept separate).")]
    for row in r.table:
        lines.append(_t(lang, f"• {row['invoice_number']} ({row['invoice_id']}), {row['supplier_name']}: fällig am "
                        f"{format_date(row['due_date'], lang)}, {_days(row['days_overdue'], lang)} überfällig, "
                        f"{format_amount(row['gross_amount'], row['currency'], lang)}, "
                        f"{V.label(V.PAYMENT_STATUS, row['payment_status'], lang)}",
                        f"• {row['invoice_number']} ({row['invoice_id']}), {row['supplier_name']}: due "
                        f"{format_date(row['due_date'], lang)}, {_days(row['days_overdue'], lang)} overdue, "
                        f"{format_amount(row['gross_amount'], row['currency'], lang)}, "
                        f"{V.label(V.PAYMENT_STATUS, row['payment_status'], lang)}"))
    if n > len(r.table):
        lines.append(_t(lang, f"(die ersten {len(r.table)} von {n} angezeigt)", f"(first {len(r.table)} of {n} shown)"))
    lines.append(_ref_note(f, lang))
    return "\n".join(lines)


def _render_pending(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    n = f["summary"]["invoices"]
    if not n:
        return _t(lang, "Derzeit wartet keine Rechnung auf eine Genehmigung.", "No invoice is currently awaiting approval.")
    lines = [_t(lang, f"{n} Rechnung(en) warten auf eine Genehmigung:", f"{n} invoice(s) are awaiting approval:")]
    for row in r.table:
        dep = V.department(row, lang)
        who = V.label(V.ROLE, row["approval_role"], lang) + (f", {dep}" if dep else "")
        esc = ""
        if row.get("escalation_status") and row["escalation_status"] != "none":
            esc = _t(lang, " — Erinnerung/Eskalation erfolgt", " — reminder/escalation sent")
        lines.append(_t(lang, f"• {row['invoice_number']} ({row['invoice_id']}), {row['supplier_name']}, "
                        f"{format_amount(row['gross_amount'], row['currency'], lang)}: wartet seit "
                        f"{format_date(row['assigned_at'], lang)} ({_days(row['days_waiting'], lang)}) auf {who}{esc}",
                        f"• {row['invoice_number']} ({row['invoice_id']}), {row['supplier_name']}, "
                        f"{format_amount(row['gross_amount'], row['currency'], lang)}: waiting since "
                        f"{format_date(row['assigned_at'], lang)} ({_days(row['days_waiting'], lang)}) for {who}{esc}"))
    lines.append(_ref_note(f, lang))
    return "\n".join(lines)


def _render_statistics(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    counts = f["status_counts"]
    total = sum(c["invoices"] for c in counts)
    if not total:
        return _t(lang, "Für diesen Zeitraum sind keine Rechnungen erfasst.", "No invoices are recorded for this period.")
    by_payment: dict[str, int] = {}
    for c in counts:
        by_payment[c["payment_status"]] = by_payment.get(c["payment_status"], 0) + c["invoices"]
    parts = ", ".join(f"{V.label(V.PAYMENT_STATUS, k, lang)}: {v}" for k, v in sorted(by_payment.items(), key=lambda x: -x[1]))
    lines = [_t(lang, f"Insgesamt {total} Rechnungen{_period(f, lang)}. Nach Zahlungsstatus: {parts}.",
                f"{total} invoices in total{_period(f, lang)}. By payment status: {parts}.")]
    if f["open"]:
        for o in f["open"]:
            lines.append(_t(lang, f"Aktuell offen (unbezahlt, nicht abgelehnt): {o['invoices']} Rechnung(en) über "
                            f"{format_amount(o['gross_amount'], o['currency'], lang)}, davon {o['overdue_invoices']} überfällig.",
                            f"Currently open (unpaid, not rejected): {o['invoices']} invoice(s) totalling "
                            f"{format_amount(o['gross_amount'], o['currency'], lang)}, {o['overdue_invoices']} overdue."))
    else:
        lines.append(_t(lang, "Aktuell sind keine Rechnungen offen.", "No invoices are currently open."))
    lines.append(_ref_note(f, lang))
    return "\n".join(lines)


def _render_supplier_exceptions(r: RoutedResult, lang: Language) -> str:
    if "stage6_assessment" in r.missing:
        return _t(lang, "Die Ergebnisse des Ausnahmeagenten (Stufe 6) sind in der Datenbank nicht verfügbar.",
                  "The exception-agent results (Stage 6) are not available in the database.")
    if not r.table:
        return _t(lang, "Für diesen Zeitraum hat der Ausnahmeagent keine Ausnahmen festgestellt.",
                  "The exception agent found no exceptions for this period.")
    lines = [_t(lang, f"Lieferanten mit den meisten Rechnungen, die der Ausnahmeagent nicht zur Freigabe empfohlen hat"
                f"{_period(r.facts, lang)}:",
                f"Suppliers with the most invoices the exception agent did not recommend for approval"
                f"{_period(r.facts, lang)}:")]
    for i, row in enumerate(r.table, 1):
        lines.append(_t(lang, f"{i}. {row['supplier_name']} ({row['supplier_id']}): {row['invoices_with_exceptions']} von "
                        f"{row['invoices_assessed']} Rechnungen, {row['findings']} Befunde ({row['critical_findings']} kritisch)",
                        f"{i}. {row['supplier_name']} ({row['supplier_id']}): {row['invoices_with_exceptions']} of "
                        f"{row['invoices_assessed']} invoices, {row['findings']} findings ({row['critical_findings']} critical)"))
    lines.append(SIMULATED_NOTE[lang])
    return "\n".join(lines)


def _render_exception_summary(r: RoutedResult, lang: Language) -> str:
    f = r.facts
    if not f.get("decisions"):
        return _t(lang, "Die Ergebnisse des Ausnahmeagenten (Stufe 6) sind in der Datenbank nicht verfügbar.",
                  "The exception-agent results (Stage 6) are not available in the database.")
    total = sum(d["invoices"] for d in f["decisions"])
    parts = ", ".join(f"{V.label(V.DECISION, d['decision'], lang)}: {d['invoices']}" for d in f["decisions"])
    lines = [_t(lang, f"Der Ausnahmeagent hat {total} Rechnungen bewertet: {parts}.",
                f"The exception agent assessed {total} invoices: {parts}.")]
    run = f.get("run")
    if run:
        lines.append(_t(lang, f"Letzter Lauf: {format_date(run['finished_at'], lang)} (Version {run['agent_version']}).",
                        f"Latest run: {format_date(run['finished_at'], lang)} (version {run['agent_version']})."))
    queue = f.get("review_queue") or []
    pending = sum(q["invoices"] for q in queue if q["status"] == "pending")
    if queue:
        lines.append(_t(lang, f"Menschliche Prüfung ausstehend: {pending} Rechnung(en).",
                        f"Human review pending: {pending} invoice(s)."))
    if r.table:
        lines.append(_t(lang, "Häufigste Befunde (ohne reine Info-Hinweise):", "Most frequent findings (excluding "
                        "informational notes):"))
        for row in r.table:
            lines.append(f"• {row['rule']} ({V.label(V.CHECK_GROUP, row['check_name'], lang)}, "
                         f"{V.label(V.SEVERITY, row['severity'], lang)}): " +
                         _t(lang, f"{row['invoices']} Rechnungen", f"{row['invoices']} invoices"))
    lines.append(SIMULATED_NOTE[lang])
    return "\n".join(lines)


def _render_processing(r: RoutedResult, lang: Language) -> str:
    if not r.table:
        return _t(lang, "Durchlaufzeiten sind nicht verfügbar.", "Processing times are not available.")
    lines = [_t(lang, "Beobachtete Durchlaufzeiten (Median, aus erfassten Zeitstempeln; verstrichene Zeit, nicht "
                "aktive Bearbeitungszeit):", "Observed lead times (median, from recorded timestamps; elapsed time, "
                "not active working time):")]
    for row in r.table:
        lines.append(_t(lang, f"• {V.label(V.PROCESSING_STAGE, row['stage'], lang)}: "
                        f"{format_hours_as_days(row['median_hours'], lang)} (P90 "
                        f"{format_hours_as_days(row['p90_hours'], lang)}; {row['invoices_measured']} Rechnungen gemessen)",
                        f"• {V.label(V.PROCESSING_STAGE, row['stage'], lang)}: "
                        f"{format_hours_as_days(row['median_hours'], lang)} (P90 "
                        f"{format_hours_as_days(row['p90_hours'], lang)}; {row['invoices_measured']} invoices measured)"))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Clarifications, errors and system messages
# ---------------------------------------------------------------------------
def _render_clarification(r: RoutedResult, lang: Language) -> str:
    kind = r.facts.get("clarify")
    if kind == "need_invoice":
        return _t(lang, "Um welche Rechnung geht es? Bitte nennen Sie die Rechnungsnummer oder die Rechnungs-ID "
                  "(z. B. INV-000123).", "Which invoice do you mean? Please give the invoice number or invoice ID "
                  "(for example INV-000123).")
    if kind == "need_supplier":
        return _t(lang, "Welchen Lieferanten meinen Sie? Bitte nennen Sie den Namen oder die Lieferanten-ID "
                  "(z. B. SUP-0017).", "Which supplier do you mean? Please give the name or supplier ID "
                  "(for example SUP-0017).")
    if kind == "ambiguous_invoice":
        lines = [_t(lang, "Diese Rechnungsnummer passt zu mehreren Rechnungen. Welche meinen Sie?",
                    "This invoice number matches several invoices. Which one do you mean?")]
        for row in r.table:
            lines.append(f"• {row['invoice_id']}: {row['supplier_name']}, {format_date(row['invoice_date'], lang)}, "
                         f"{format_amount(row['gross_amount'], row['currency'], lang)}")
        return "\n".join(lines)
    if kind == "ambiguous_supplier":
        lines = [_t(lang, "Das passt zu mehreren Lieferanten. Welchen meinen Sie?",
                    "That matches several suppliers. Which one do you mean?")]
        lines += [f"• {row['supplier_id']}: {row['supplier_name']}" for row in r.table]
        return "\n".join(lines)
    return _t(lang, "Können Sie die Frage bitte genauer stellen?", "Could you please be more specific?")


def render_not_found(refs: list[str], lang: Language, *, supplier: bool = False) -> str:
    joined = ", ".join(refs)
    if supplier:
        return _t(lang, f"Ich habe keinen Lieferanten {joined} gefunden. Bitte prüfen Sie die Angabe.",
                  f"I could not find a supplier {joined}. Please check the reference.")
    return _t(lang, f"Ich habe keine Rechnung zu {joined} gefunden. Bitte prüfen Sie die Rechnungsnummer oder nennen "
              "Sie die Rechnungs-ID (z. B. INV-000123).",
              f"I could not find an invoice for {joined}. Please check the invoice number or give the invoice ID "
              "(for example INV-000123).")


HELP = {
    DE: ("Ich beantworte Fragen zu Rechnungen und Lieferanten der (fiktiven) NordWerk GmbH, zum Beispiel: "
         "„Wo ist meine Rechnung INV-000711?“, „Wann wird Rechnung RE-2026-00326 bezahlt?“, „Warum wurde Rechnung "
         "INV-000643 blockiert?“, „Welche Rechnungen sind überfällig?“, „Welche Rechnungen warten auf Genehmigung?“, "
         "„Wie viele Rechnungen sind aktuell offen?“, „Welche Lieferanten haben die meisten Ausnahmen?“. "
         "Ich kann nur lesen — ich zahle, genehmige oder ändere nichts."),
    EN: ("I answer questions about invoices and suppliers of the (fictional) NordWerk GmbH, for example: "
         "\"Where is my invoice INV-000711?\", \"When will invoice RE-2026-00326 be paid?\", \"Why was invoice "
         "INV-000643 blocked?\", \"Which invoices are overdue?\", \"How many invoices are awaiting approval?\", "
         "\"Which suppliers have the most exceptions?\". I can only read data — I do not pay, approve or change anything."),
}

ERRORS = {
    "missing_database": ("Die Datenbank wurde nicht gefunden. Bitte zuerst die Pipeline ausführen "
                         "(scripts/run_data_pipeline.py --full-refresh).",
                         "The database was not found. Please run the pipeline first "
                         "(scripts/run_data_pipeline.py --full-refresh)."),
    "missing_table": ("Eine benötigte Tabelle fehlt in der Datenbank. Bitte die Pipeline-Schritte der früheren Stufen "
                      "ausführen.", "A required table is missing from the database. Please run the earlier pipeline "
                      "stages."),
    "timeout": ("Die Abfrage hat zu lange gedauert und wurde abgebrochen. Bitte versuchen Sie es erneut.",
                "The query took too long and was stopped. Please try again."),
    "invalid_parameter": ("Die Angabe hat ein ungültiges Format.", "The reference has an invalid format."),
    "database_error": ("Die Datenbank konnte die Anfrage nicht beantworten. Es wurden keine Daten geändert.",
                       "The database could not answer the request. No data was changed."),
    "unknown_template": ("Diese Abfrage ist nicht zugelassen.", "This query is not permitted."),
}

REFUSALS = {
    "run_sql": ("Ich führe keine SQL-Befehle aus. Ich beantworte Fragen ausschließlich mit vordefinierten, "
                "schreibgeschützten Abfragen.", "I do not run SQL statements. I answer questions only through "
                "predefined, read-only queries."),
    "pay": ("Ich kann keine Zahlungen auslösen — ich habe nur Lesezugriff. Zahlungen erfolgen im Finanzsystem durch "
            "berechtigte Personen.", "I cannot trigger payments — I only have read access. Payments are made in the "
            "finance system by authorised people."),
    "approve": ("Ich kann keine Rechnungen genehmigen — ich habe nur Lesezugriff. Für eine Prüfung nutzen Sie bitte "
                "den Review-Workflow des Ausnahmeagenten.", "I cannot approve invoices — I only have read access. "
                "Please use the exception agent's review workflow."),
    "reject": ("Ich kann keine Rechnungen ablehnen — ich habe nur Lesezugriff.",
               "I cannot reject invoices — I only have read access."),
    "modify": ("Ich kann keine Daten ändern oder löschen — ich habe nur Lesezugriff. Stammdatenänderungen laufen über "
               "den geprüften Änderungsprozess.", "I cannot change or delete data — I only have read access. Master "
               "data changes go through the verified change process."),
    "send_email": ("Ich versende keine E-Mails. Entwürfe des Ausnahmeagenten müssen von einem Menschen geprüft und "
                   "versendet werden.", "I do not send e-mails. Drafts from the exception agent must be reviewed and "
                   "sent by a person."),
}


def render(r: RoutedResult, lang: Language) -> str:
    """Text for a routed result in ``lang``."""
    if r.kind is ResponseKind.CLARIFICATION:
        return _render_clarification(r, lang)
    if r.kind is ResponseKind.NOT_FOUND:
        return render_not_found(r.facts.get("not_found", []), lang, supplier=r.intent is Intent.SUPPLIER_LOOKUP)
    if r.kind is ResponseKind.UNSUPPORTED:
        return _t(lang, "Diese Frage kann ich leider nicht beantworten. ", "Sorry, I cannot answer that question. ") + HELP[lang]
    renderer = {
        Intent.OVERDUE_INVOICES: _render_overdue, Intent.PENDING_APPROVALS: _render_pending,
        Intent.INVOICE_STATISTICS: _render_statistics, Intent.SUPPLIER_EXCEPTIONS: _render_supplier_exceptions,
        Intent.EXCEPTION_SUMMARY: _render_exception_summary, Intent.PROCESSING_STATISTICS: _render_processing,
        Intent.SUPPLIER_LOOKUP: _render_supplier,
    }.get(r.intent, _render_invoice)
    return renderer(r, lang)
