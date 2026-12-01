"""Routes a classified intent to whitelisted query templates and applies the documented business rules.

The router never writes SQL. It picks templates by name, binds validated values, and turns the returned rows
into a :class:`RoutedResult` — structured facts that :mod:`response_generator` renders in German or English.

Business rules (see docs/methodology/CHATBOT_QUERY_METHODOLOGY.md):

* **Paid** — ``payment_status = 'paid'`` or a recorded ``payment_date``. A paid invoice is never overdue.
* **Not payable** — rejected in the operational record (``payment_status = 'not_payable'`` or
  ``processing_status = 'rejected'``). This is a recorded rejection, unlike a simulated Stage 6 decision.
* **Overdue** — not paid, not rejected, no payment date and ``due_date < reference date``.
* **Scheduled** — ``payment_status = 'scheduled'``; a planned execution date is only quoted if a payment record
  with status ``scheduled`` carries a ``scheduled_date``. A due date is never presented as a payment date.
* **Reference date** — injectable; by default the warehouse snapshot date (``silver.company.snapshot_date``),
  because the synthetic history ends there. It is stated in every date-dependent answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from transmutiq.chatbot.database_retriever import DatabaseRetriever, RetrievalError
from transmutiq.chatbot.language import as_date
from transmutiq.chatbot.schemas import (
    MAX_LIST_ROWS,
    INVOICE_INTENTS,
    SUPPLIER_INTENTS,
    ClassifiedIntent,
    Intent,
    ResponseKind,
)


@dataclass
class ConversationContext:
    """Limited, controlled memory: only the last unambiguous invoice and supplier references and the language."""

    invoice_id: str | None = None
    supplier_id: str | None = None
    language: str | None = None
    language_locked: bool = False
    turns: int = 0

    def reset(self, *, keep_language: bool = True) -> None:
        lang, locked = self.language, self.language_locked
        self.invoice_id = self.supplier_id = None
        self.turns = 0
        self.language, self.language_locked = (lang, locked) if keep_language else (None, False)


@dataclass
class RoutedResult:
    kind: ResponseKind
    intent: Intent
    facts: dict[str, Any] = field(default_factory=dict)
    table: list[dict[str, Any]] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    simulated: bool = False
    estimate: bool = False
    invoice_id: str | None = None
    supplier_id: str | None = None


# ---------------------------------------------------------------------------
# Pure business rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PaymentState:
    category: str  # paid | scheduled | overdue | not_yet_paid | payment_failed | not_payable | unavailable
    payment_date: date | None = None
    due_date: date | None = None
    scheduled_date: date | None = None
    payment_run_id: str | None = None
    days_overdue: int | None = None
    days_paid_after_due: int | None = None
    last_payment_record_status: str | None = None
    overdue: bool = False


def payment_state(invoice: dict[str, Any] | None, payments: list[dict[str, Any]], reference: date) -> PaymentState:
    """Classify the payment situation of one invoice from its database row and payment records."""
    if not invoice:
        return PaymentState("unavailable")
    status = invoice.get("payment_status")
    due = as_date(invoice.get("due_date"))
    paid_on = as_date(invoice.get("payment_date"))
    last = payments[-1]["status"] if payments else None
    if status == "paid" or paid_on is not None:
        late = (paid_on - due).days if (paid_on and due) else None
        return PaymentState("paid", payment_date=paid_on, due_date=due, days_paid_after_due=late,
                            last_payment_record_status=last)
    if status == "not_payable" or invoice.get("processing_status") == "rejected" or invoice.get("is_rejected"):
        return PaymentState("not_payable", due_date=due, last_payment_record_status=last)
    overdue = bool(due and due < reference)
    days = (reference - due).days if overdue and due else None
    if status == "scheduled":
        planned = [p for p in payments if p.get("status") == "scheduled" and p.get("scheduled_date")]
        if planned:
            p = planned[-1]
            return PaymentState("scheduled", due_date=due, scheduled_date=as_date(p["scheduled_date"]),
                                payment_run_id=p.get("payment_run_id"), last_payment_record_status=last,
                                overdue=overdue, days_overdue=days)
        return PaymentState("scheduled", due_date=due, last_payment_record_status=last, overdue=overdue,
                            days_overdue=days)
    if status == "payment_failed":
        return PaymentState("payment_failed", due_date=due, last_payment_record_status=last, overdue=overdue,
                            days_overdue=days)
    if status == "unpaid" or status is None:
        if due is None:
            return PaymentState("unavailable", last_payment_record_status=last)
        return PaymentState("overdue" if overdue else "not_yet_paid", due_date=due, overdue=overdue,
                            days_overdue=days, last_payment_record_status=last)
    return PaymentState("unavailable", due_date=due, last_payment_record_status=last)


def number_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())[:40]


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------
class QueryRouter:
    def __init__(self, retriever: DatabaseRetriever, supplier_names: dict[str, str] | None = None) -> None:
        self.retriever = retriever
        self.supplier_names = supplier_names or {}

    def route(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        intent = ci.intent
        with self.retriever.connect() as con:
            self._con = con
            try:
                if intent in INVOICE_INTENTS:
                    return self._invoice_intent(ci, ctx, reference)
                if intent in SUPPLIER_INTENTS:
                    return self._supplier_lookup(ci, ctx, reference)
                handler = {
                    Intent.OVERDUE_INVOICES: self._overdue,
                    Intent.PENDING_APPROVALS: self._pending_approvals,
                    Intent.INVOICE_STATISTICS: self._statistics,
                    Intent.SUPPLIER_EXCEPTIONS: self._supplier_exceptions,
                    Intent.EXCEPTION_SUMMARY: self._exception_summary,
                    Intent.PROCESSING_STATISTICS: self._processing,
                }.get(intent)
                if handler is None:
                    return RoutedResult(ResponseKind.UNSUPPORTED, Intent.UNKNOWN_INTENT)
                return handler(ci, ctx, reference)
            finally:
                self._con = None

    def _run(self, result: RoutedResult, name: str, **params: Any) -> list[dict[str, Any]]:
        rows = self.retriever.run(name, self._con, **params).rows
        result.templates.append(name)
        return rows

    def _optional(self, result: RoutedResult, name: str, missing_key: str, **params: Any) -> list[dict[str, Any]]:
        """Like :meth:`_run`, but a missing table (e.g. Stage 6 not run yet) is reported as missing data."""
        try:
            return self._run(result, name, **params)
        except RetrievalError as exc:
            if exc.kind != "missing_table":
                raise
            result.missing.append(missing_key)
            return []

    # -- reference resolution ------------------------------------------------
    def _resolve_invoice(self, ci: ClassifiedIntent, ctx: ConversationContext,
                         result: RoutedResult) -> dict[str, Any] | None:
        ents = ci.entities
        if ents.invoice_ids:
            iid = ents.invoice_ids[0]
            rows = self._run(result, "invoice_by_id", invoice_id=iid)
            if not rows:
                result.kind = ResponseKind.NOT_FOUND
                result.facts["not_found"] = [iid]
                return None
            return rows[0]
        if ents.invoice_numbers:
            matches: list[dict[str, Any]] = []
            for token in ents.invoice_numbers:
                key = number_key(token)
                if not key:
                    continue
                matches += self._run(result, "invoices_by_number", number_key=key)
            if ents.supplier_ids:
                matches = [m for m in matches if m["supplier_id"] in ents.supplier_ids] or matches
            unique = {m["invoice_id"]: m for m in matches}
            if len(unique) == 1:
                return self._run(result, "invoice_by_id", invoice_id=next(iter(unique)))[0]
            if len(unique) > 1:
                result.kind = ResponseKind.CLARIFICATION
                result.facts["clarify"] = "ambiguous_invoice"
                result.table = list(unique.values())[:10]
                return None
            result.kind = ResponseKind.NOT_FOUND
            result.facts["not_found"] = list(ents.invoice_numbers)
            return None
        if ctx.invoice_id:
            ci.used_context = True
            rows = self._run(result, "invoice_by_id", invoice_id=ctx.invoice_id)
            if rows:
                return rows[0]
        result.kind = ResponseKind.CLARIFICATION
        result.facts["clarify"] = "need_invoice"
        return None

    def _resolve_supplier(self, ci: ClassifiedIntent, ctx: ConversationContext,
                          result: RoutedResult) -> dict[str, Any] | None:
        ents = ci.entities
        if ents.supplier_ids:
            sid = ents.supplier_ids[0]
            rows = self._run(result, "supplier_by_id", supplier_id=sid)
            if not rows:
                result.kind = ResponseKind.NOT_FOUND
                result.facts["not_found"] = [sid]
                return None
            return rows[0]
        if ents.supplier_name:
            ids = ents.supplier_name.split("|")
            result.kind = ResponseKind.CLARIFICATION
            result.facts["clarify"] = "ambiguous_supplier"
            result.table = [{"supplier_id": i, "supplier_name": self.supplier_names.get(i, i)} for i in ids]
            return None
        if ctx.supplier_id:
            ci.used_context = True
            rows = self._run(result, "supplier_by_id", supplier_id=ctx.supplier_id)
            if rows:
                return rows[0]
        result.kind = ResponseKind.CLARIFICATION
        result.facts["clarify"] = "need_supplier"
        return None

    # -- invoice intents -------------------------------------------------------
    def _invoice_intent(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        inv = self._resolve_invoice(ci, ctx, result)
        if inv is None:
            return result
        iid = inv["invoice_id"]
        result.invoice_id, result.supplier_id = iid, inv.get("supplier_id")
        result.facts["invoice"] = inv
        result.facts["reference_date"] = reference
        payments = self._run(result, "invoice_payments", invoice_id=iid)
        result.facts["payments"] = payments
        result.facts["payment_state"] = payment_state(inv, payments, reference)
        result.facts["asked_rejected"] = any(re.search(r"abgelehnt|rejected|declined|zurückgewiesen", t)
                                             for t in ci.matched_terms)
        if ci.intent in (Intent.INVOICE_STATUS, Intent.INVOICE_LOOKUP, Intent.INVOICE_BLOCK_REASON):
            approvals = self._run(result, "invoice_approvals", invoice_id=iid)
            result.facts["approvals"] = approvals
            result.facts["latest_event"] = next(iter(self._run(result, "invoice_latest_event", invoice_id=iid)), None)
            assessment = next(iter(self._optional(result, "invoice_assessment", "stage6_assessment",
                                                  invoice_id=iid)), None)
            result.facts["assessment"] = assessment
            if assessment:
                result.simulated = True
                aid = assessment["audit_id"]
                result.facts["findings"] = self._run(result, "invoice_findings", audit_id=aid)
                result.facts["review"] = next(iter(self._run(result, "invoice_review", audit_id=aid)), None)
                result.facts["email_drafts"] = self._run(result, "invoice_email_drafts", audit_id=aid)
            elif "stage6_assessment" not in result.missing:
                result.missing.append("stage6_assessment")
        return result

    # -- supplier intents --------------------------------------------------------
    def _supplier_lookup(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        sup = self._resolve_supplier(ci, ctx, result)
        if sup is None:
            return result
        sid = sup["supplier_id"]
        result.supplier_id = sid
        result.facts.update(
            supplier=sup, reference_date=reference,
            performance=self._run(result, "supplier_performance", supplier_id=sid),
            open=self._run(result, "supplier_open_summary", supplier_id=sid, reference_date=reference),
            decisions=self._optional(result, "supplier_agent_decisions", "stage6_assessment", supplier_id=sid),
        )
        result.simulated = bool(result.facts["decisions"])
        return result

    # -- list and summary intents --------------------------------------------------
    def _overdue(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        result.facts["reference_date"] = reference
        result.facts["summary"] = self._run(result, "overdue_summary", reference_date=reference)
        result.table = self._run(result, "overdue_invoices", reference_date=reference, limit=10)
        return result

    def _pending_approvals(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        result.facts["reference_date"] = reference
        result.facts["summary"] = self._run(result, "pending_approval_summary")[0]
        result.table = self._run(result, "pending_approvals", reference_date=reference, limit=10)
        return result

    def _statistics(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        e = ci.entities
        result.facts.update(reference_date=reference, date_from=e.date_from, date_to=e.date_to)
        result.facts["status_counts"] = self._run(result, "invoice_status_counts", date_from=e.date_from,
                                                  date_to=e.date_to)
        result.facts["open"] = self._run(result, "open_invoice_summary", reference_date=reference,
                                         date_from=e.date_from, date_to=e.date_to)
        return result

    def _supplier_exceptions(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent, simulated=True)
        e = ci.entities
        result.facts.update(date_from=e.date_from, date_to=e.date_to)
        result.table = self._optional(result, "top_supplier_exceptions", "stage6_assessment",
                                      date_from=e.date_from, date_to=e.date_to, limit=5)
        return result

    def _exception_summary(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent, simulated=True)
        result.facts["decisions"] = self._optional(result, "exception_decision_summary", "stage6_assessment")
        if result.facts["decisions"]:
            result.facts["run"] = next(iter(self._run(result, "agent_run_info")), None)
            result.facts["review_queue"] = self._run(result, "review_queue_summary")
            result.table = self._run(result, "exception_top_rules", limit=5)
        return result

    def _processing(self, ci: ClassifiedIntent, ctx: ConversationContext, reference: date) -> RoutedResult:
        result = RoutedResult(ResponseKind.ANSWER, ci.intent)
        result.table = self._run(result, "processing_time_summary")
        return result


__all__ = ["ConversationContext", "PaymentState", "QueryRouter", "RoutedResult", "payment_state", "number_key",
           "MAX_LIST_ROWS"]
