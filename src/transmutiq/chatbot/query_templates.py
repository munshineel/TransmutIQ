"""The whitelist of read-only SQL query templates used by the chatbot.

Rules enforced here and in the tests:

* every statement is a constant string defined in this module (no formatting, concatenation or f-strings);
* every statement is a single ``SELECT`` / ``WITH`` query;
* every table or view it reads is in :data:`ALLOWED_TABLES` (operational, analytical and Stage 6 outputs only —
  the evaluation labels are never loaded into the warehouse and nothing outside the whitelist may be read);
* user values reach DuckDB only as bound, named parameters, validated against :class:`ParamSpec`;
* list templates take a bounded ``$limit`` parameter.

The LLM never sees, chooses or writes SQL: the router selects templates by name from the classified intent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from transmutiq.chatbot.schemas import INVOICE_ID_RE, INVOICE_NUMBER_RE, MAX_LIST_ROWS, SUPPLIER_ID_RE

#: Every table or view a template may read.
ALLOWED_TABLES: frozenset[str] = frozenset({
    "silver.company", "silver.suppliers", "silver.payments", "silver.approvals", "silver.process_events",
    "silver.departments",
    "gold.fact_invoice", "gold.dim_supplier", "gold.dim_employee", "gold.supplier_performance",
    "gold.processing_time_summary",
    "exception_agent.v_latest_assessments", "exception_agent.agent_findings", "exception_agent.agent_review_queue",
    "exception_agent.agent_reviews", "exception_agent.agent_email_drafts", "exception_agent.v_decision_summary",
    "exception_agent.v_rule_summary", "exception_agent.agent_runs",
})

#: Words that must never appear in a template (defence in depth on top of the read-only connection).
FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|merge|drop|create|alter|attach|detach|copy|export|import|install|load|pragma|set|"
    r"call|checkpoint|vacuum|read_csv\w*|read_parquet|read_json\w*|read_text|read_blob|glob)\b",
    re.IGNORECASE)
_TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-z_]+\.[a-z_]+)", re.IGNORECASE)


@dataclass(frozen=True)
class ParamSpec:
    """Type and format of one bound parameter."""

    kind: str  # "invoice_id" | "supplier_id" | "invoice_number" | "text_key" | "date" | "date_or_null" | "limit"
    required: bool = True

    def validate(self, name: str, value: Any) -> Any:
        if value is None:
            if self.required and self.kind != "date_or_null":
                raise ValueError(f"parameter {name} is required")
            return None
        if self.kind == "invoice_id":
            if not isinstance(value, str) or not INVOICE_ID_RE.match(value):
                raise ValueError(f"parameter {name}: invalid invoice id")
        elif self.kind == "supplier_id":
            if not isinstance(value, str) or not SUPPLIER_ID_RE.match(value):
                raise ValueError(f"parameter {name}: invalid supplier id")
        elif self.kind == "invoice_number":
            if not isinstance(value, str) or not INVOICE_NUMBER_RE.match(value):
                raise ValueError(f"parameter {name}: invalid invoice number")
        elif self.kind == "text_key":
            if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9]{1,40}", value):
                raise ValueError(f"parameter {name}: invalid key")
        elif self.kind in ("date", "date_or_null"):
            if not isinstance(value, date):
                raise ValueError(f"parameter {name}: expected a date")
        elif self.kind == "limit":
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_LIST_ROWS:
                raise ValueError(f"parameter {name}: limit must be 1..{MAX_LIST_ROWS}")
        elif self.kind == "audit_id":
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", value):
                raise ValueError(f"parameter {name}: invalid audit id")
        else:  # pragma: no cover - programming error
            raise ValueError(f"unknown parameter kind {self.kind}")
        return value


@dataclass(frozen=True)
class QueryTemplate:
    name: str
    sql: str
    params: dict[str, ParamSpec] = field(default_factory=dict)
    max_rows: int = 1
    description: str = ""

    def tables(self) -> set[str]:
        return {t.lower() for t in _TABLE_REF.findall(self.sql)}


_INVOICE_COLUMNS = (
    "invoice_id, invoice_number, supplier_id, supplier_name, invoice_date, received_date, due_date, posting_date, "
    "payment_date, currency, net_amount, vat_amount, gross_amount, processing_status, approval_status, "
    "payment_status, hold_reason, po_reference, matched_po_id, matched_gr_id, approvals_pending, "
    "approval_last_decided_at, amount_paid, is_rejected, has_exception, exception_flag_count, "
    "duplicate_of_invoice_id")

_P_INV = {"invoice_id": ParamSpec("invoice_id")}
_P_SUP = {"supplier_id": ParamSpec("supplier_id")}
_P_AUDIT = {"audit_id": ParamSpec("audit_id")}
_P_RANGE = {"date_from": ParamSpec("date_or_null", required=False),
            "date_to": ParamSpec("date_or_null", required=False)}
_OPEN = "payment_status NOT IN ('paid', 'not_payable') AND processing_status <> 'rejected'"

TEMPLATES: dict[str, QueryTemplate] = {t.name: t for t in [
    QueryTemplate(
        "company_snapshot",
        "SELECT legal_name, snapshot_date FROM silver.company LIMIT 1",
        description="Company name and data snapshot date (default reference date)."),
    QueryTemplate(
        "supplier_catalogue",
        "SELECT supplier_id, legal_name, trading_name FROM silver.suppliers ORDER BY supplier_id",
        max_rows=10_000, description="Supplier names for entity matching."),
    QueryTemplate(
        "invoice_by_id",
        "SELECT " + _INVOICE_COLUMNS + " FROM gold.fact_invoice WHERE invoice_id = $invoice_id",
        _P_INV, description="One invoice (grain: invoice)."),
    QueryTemplate(
        "invoices_by_number",
        "SELECT invoice_id, invoice_number, supplier_id, supplier_name, invoice_date, gross_amount, currency "
        "FROM gold.fact_invoice WHERE regexp_replace(lower(invoice_number), '[^a-z0-9]', '', 'g') = $number_key "
        "ORDER BY invoice_date, invoice_id LIMIT 10",
        {"number_key": ParamSpec("text_key")}, max_rows=10,
        description="Invoices whose printed number matches (separators and case ignored)."),
    QueryTemplate(
        "invoice_payments",
        "SELECT payment_id, payment_run_id, scheduled_date, payment_date, amount, currency, status, method "
        "FROM silver.payments WHERE invoice_id = $invoice_id ORDER BY scheduled_date, payment_id",
        _P_INV, max_rows=10, description="Simulated payment records of one invoice."),
    QueryTemplate(
        "invoice_approvals",
        "SELECT a.step_number, a.approval_level, a.approval_role, a.assigned_at, a.decided_at, a.outcome, "
        "a.is_pending, a.escalation_status, e.department_name, e.department_name_de "
        "FROM silver.approvals a LEFT JOIN gold.dim_employee e ON e.employee_id = a.employee_id "
        "WHERE a.invoice_id = $invoice_id ORDER BY a.step_number, a.assigned_at",
        _P_INV, max_rows=10, description="Approval steps of one invoice (no personal names)."),
    QueryTemplate(
        "invoice_latest_event",
        "SELECT p.activity, p.event_timestamp, p.outcome, d.name AS department_name, d.name_de AS department_name_de "
        "FROM silver.process_events p LEFT JOIN silver.departments d ON d.department_id = p.department_id "
        "WHERE p.invoice_id = $invoice_id ORDER BY p.event_timestamp DESC, p.case_event_sequence DESC LIMIT 1",
        _P_INV, description="Latest recorded process activity of one invoice."),
    QueryTemplate(
        "invoice_assessment",
        "SELECT audit_id, run_id, processed_at, agent_version, risk_score, risk_band, decision, decision_rule, "
        "requires_human_review, review_priority, finding_count, critical_finding_count, blocking_finding_count, "
        "explanation_en, explanation_de FROM exception_agent.v_latest_assessments "
        "WHERE recorded_invoice_id = $invoice_id AND source = 'operational_record' LIMIT 1",
        _P_INV, description="Latest Stage 6 simulated assessment of one invoice."),
    QueryTemplate(
        "invoice_findings",
        "SELECT rule, check_name, title, severity, expected_value, observed_value, recommended_action, risk_points, "
        "blocks_approval, critical_control FROM exception_agent.agent_findings WHERE audit_id = $audit_id "
        "ORDER BY critical_control DESC, blocks_approval DESC, risk_points DESC, rule LIMIT 8",
        _P_AUDIT, max_rows=8, description="Findings of one Stage 6 assessment."),
    QueryTemplate(
        "invoice_review",
        "SELECT q.status, q.priority, q.agent_decision, q.final_status, r.human_decision, r.reviewed_at, "
        "r.is_override FROM exception_agent.agent_review_queue q LEFT JOIN exception_agent.agent_reviews r "
        "ON r.review_id = q.last_review_id WHERE q.audit_id = $audit_id LIMIT 1",
        _P_AUDIT, description="Human-review status of one Stage 6 assessment."),
    QueryTemplate(
        "invoice_email_drafts",
        "SELECT template, language, status FROM exception_agent.agent_email_drafts WHERE audit_id = $audit_id "
        "ORDER BY template LIMIT 5",
        _P_AUDIT, max_rows=5, description="Supplier e-mail drafts (never sent) for one assessment."),
    QueryTemplate(
        "overdue_invoices",
        "SELECT invoice_id, invoice_number, supplier_name, due_date, gross_amount, currency, payment_status, "
        "processing_status, CAST(date_diff('day', due_date, CAST($reference_date AS DATE)) AS INTEGER) AS days_overdue FROM gold.fact_invoice "
        "WHERE " + _OPEN + " AND payment_date IS NULL AND due_date < CAST($reference_date AS DATE) "
        "ORDER BY due_date, invoice_id LIMIT $limit",
        {"reference_date": ParamSpec("date"), "limit": ParamSpec("limit")}, max_rows=MAX_LIST_ROWS,
        description="Unpaid, non-rejected invoices past their due date."),
    QueryTemplate(
        "overdue_summary",
        "SELECT currency, COUNT(*) AS invoices, SUM(gross_amount) AS gross_amount FROM gold.fact_invoice "
        "WHERE " + _OPEN + " AND payment_date IS NULL AND due_date < CAST($reference_date AS DATE) GROUP BY currency "
        "ORDER BY currency",
        {"reference_date": ParamSpec("date")}, max_rows=10, description="Overdue totals per currency."),
    QueryTemplate(
        "pending_approvals",
        "SELECT f.invoice_id, f.invoice_number, f.supplier_name, f.gross_amount, f.currency, a.approval_role, "
        "a.approval_level, a.assigned_at, a.escalation_status, e.department_name, e.department_name_de, "
        "CAST(date_diff('day', CAST(a.assigned_at AS DATE), CAST($reference_date AS DATE)) AS INTEGER) AS days_waiting "
        "FROM silver.approvals a JOIN gold.fact_invoice f ON f.invoice_id = a.invoice_id "
        "LEFT JOIN gold.dim_employee e ON e.employee_id = a.employee_id "
        "WHERE a.is_pending ORDER BY a.assigned_at, f.invoice_id LIMIT $limit",
        {"reference_date": ParamSpec("date"), "limit": ParamSpec("limit")}, max_rows=MAX_LIST_ROWS,
        description="Open approval steps."),
    QueryTemplate(
        "pending_approval_summary",
        "SELECT COUNT(DISTINCT a.invoice_id) AS invoices, COUNT(*) AS open_steps FROM silver.approvals a "
        "WHERE a.is_pending",
        description="Number of invoices with an open approval step."),
    QueryTemplate(
        "invoice_status_counts",
        "SELECT processing_status, payment_status, COUNT(*) AS invoices FROM gold.fact_invoice "
        "WHERE (CAST($date_from AS DATE) IS NULL OR invoice_date >= CAST($date_from AS DATE)) AND (CAST($date_to AS DATE) IS NULL OR invoice_date <= CAST($date_to AS DATE)) "
        "GROUP BY processing_status, payment_status ORDER BY invoices DESC, processing_status, payment_status",
        _P_RANGE, max_rows=50, description="Invoice counts by processing and payment status."),
    QueryTemplate(
        "open_invoice_summary",
        "SELECT currency, COUNT(*) AS invoices, SUM(gross_amount) AS gross_amount, "
        "COUNT(*) FILTER (WHERE due_date < CAST($reference_date AS DATE)) AS overdue_invoices FROM gold.fact_invoice "
        "WHERE " + _OPEN + " AND payment_date IS NULL "
        "AND (CAST($date_from AS DATE) IS NULL OR invoice_date >= CAST($date_from AS DATE)) AND (CAST($date_to AS DATE) IS NULL OR invoice_date <= CAST($date_to AS DATE)) "
        "GROUP BY currency ORDER BY currency",
        {"reference_date": ParamSpec("date"), **_P_RANGE}, max_rows=10,
        description="Open (unpaid, not rejected) invoices per currency."),
    QueryTemplate(
        "supplier_by_id",
        "SELECT supplier_id, supplier_name, trading_name, supplier_country, supplier_category, supplier_status, "
        "risk_class, supplier_currency, payment_terms_days, payment_block, master_data_incomplete "
        "FROM gold.dim_supplier WHERE supplier_id = $supplier_id",
        _P_SUP, description="Supplier master view (no bank details)."),
    QueryTemplate(
        "supplier_performance",
        "SELECT currency, invoice_count, total_gross_amount, paid_invoice_count, paid_late_count, "
        "avg_days_paid_after_due, avg_days_receipt_to_payment, exception_invoice_count, exception_rate "
        "FROM gold.supplier_performance WHERE supplier_id = $supplier_id ORDER BY currency",
        _P_SUP, max_rows=10, description="Invoice volume and payment performance per currency."),
    QueryTemplate(
        "supplier_open_summary",
        "SELECT currency, COUNT(*) AS open_invoices, SUM(gross_amount) AS open_amount, "
        "COUNT(*) FILTER (WHERE due_date < CAST($reference_date AS DATE)) AS overdue_invoices FROM gold.fact_invoice "
        "WHERE supplier_id = $supplier_id AND " + _OPEN + " AND payment_date IS NULL GROUP BY currency "
        "ORDER BY currency",
        {"supplier_id": ParamSpec("supplier_id"), "reference_date": ParamSpec("date")}, max_rows=10,
        description="Open and overdue invoices of one supplier."),
    QueryTemplate(
        "supplier_agent_decisions",
        "SELECT decision, COUNT(*) AS invoices, SUM(finding_count) AS findings "
        "FROM exception_agent.v_latest_assessments WHERE supplier_id = $supplier_id "
        "AND source = 'operational_record' GROUP BY decision ORDER BY decision",
        _P_SUP, max_rows=10, description="Stage 6 simulated decisions for one supplier."),
    QueryTemplate(
        "top_supplier_exceptions",
        "SELECT a.supplier_id, a.supplier_name, "
        "COUNT(*) FILTER (WHERE a.decision <> 'APPROVE_SIMULATED') AS invoices_with_exceptions, "
        "COUNT(*) AS invoices_assessed, SUM(a.finding_count) AS findings, "
        "SUM(a.critical_finding_count) AS critical_findings "
        "FROM exception_agent.v_latest_assessments a JOIN gold.fact_invoice f ON f.invoice_id = a.recorded_invoice_id "
        "WHERE a.source = 'operational_record' "
        "AND (CAST($date_from AS DATE) IS NULL OR f.invoice_date >= CAST($date_from AS DATE)) AND (CAST($date_to AS DATE) IS NULL OR f.invoice_date <= CAST($date_to AS DATE)) "
        "GROUP BY a.supplier_id, a.supplier_name HAVING COUNT(*) FILTER (WHERE a.decision <> 'APPROVE_SIMULATED') > 0 "
        "ORDER BY invoices_with_exceptions DESC, findings DESC, a.supplier_id LIMIT $limit",
        {**_P_RANGE, "limit": ParamSpec("limit")}, max_rows=MAX_LIST_ROWS,
        description="Suppliers ranked by invoices the Stage 6 agent did not approve."),
    QueryTemplate(
        "exception_decision_summary",
        "SELECT decision, invoices, avg_risk_score, with_critical_findings FROM exception_agent.v_decision_summary "
        "WHERE source = 'operational_record' ORDER BY invoices DESC",
        max_rows=10, description="Stage 6 simulated decisions."),
    QueryTemplate(
        "exception_top_rules",
        "SELECT rule, check_name, severity, findings, invoices FROM exception_agent.v_rule_summary "
        "WHERE severity <> 'info' ORDER BY invoices DESC, rule LIMIT $limit",
        {"limit": ParamSpec("limit")}, max_rows=MAX_LIST_ROWS, description="Most frequent non-informational Stage 6 findings."),
    QueryTemplate(
        "review_queue_summary",
        "SELECT status, priority, COUNT(*) AS invoices FROM exception_agent.agent_review_queue "
        "GROUP BY status, priority ORDER BY status, priority",
        max_rows=20, description="Human-review queue."),
    QueryTemplate(
        "agent_run_info",
        "SELECT run_id, finished_at, agent_version, llm_mode, invoices_assessed FROM exception_agent.agent_runs "
        "ORDER BY finished_at DESC LIMIT 1",
        description="Latest Stage 6 run."),
    QueryTemplate(
        "processing_time_summary",
        "SELECT stage_order, stage, invoices_measured, invoices_not_measurable, median_hours, avg_hours, p90_hours "
        "FROM gold.processing_time_summary ORDER BY stage_order",
        max_rows=20, description="Observed invoice lifecycle durations (Stage 2)."),
]}


def validate_templates(templates: dict[str, QueryTemplate] | None = None) -> None:
    """Raise ``ValueError`` if any template breaks the whitelist rules (called at import and in the tests)."""
    for name, t in (templates or TEMPLATES).items():
        sql = t.sql.strip()
        if not re.match(r"^(select|with)\b", sql, re.IGNORECASE):
            raise ValueError(f"template {name} is not a SELECT")
        if ";" in sql:
            raise ValueError(f"template {name} contains a statement separator")
        if FORBIDDEN_SQL.search(sql):
            raise ValueError(f"template {name} contains a forbidden keyword")
        unknown = t.tables() - ALLOWED_TABLES
        if unknown:
            raise ValueError(f"template {name} reads non-whitelisted tables {sorted(unknown)}")
        placeholders = set(re.findall(r"\$([a-z_]+)", sql))
        if placeholders != set(t.params):
            raise ValueError(f"template {name}: placeholders {sorted(placeholders)} != params {sorted(t.params)}")


validate_templates()
