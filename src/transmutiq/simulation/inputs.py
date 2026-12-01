"""Measured inputs of the business-impact simulation, read read-only from the DuckDB warehouse.

Everything here is a count or timestamp from operational records and earlier-stage outputs:

* ``gold.fact_invoice`` — the invoice population, formats, amounts, payment facts, duplicate links;
* ``silver.process_events`` — recorded manual touches per invoice (the same definitions as the Stage 4 effort
  pools: registration, supplier identification, validation passes, PO / goods-receipt matching, exception events);
* ``silver.emails`` / ``silver.support_tickets`` — supplier correspondence, status inquiries, approval admin;
* ``gold.invoice_processing_times`` — observed elapsed hours per lifecycle step;
* ``silver.payments`` — downstream payment problems (returned, amount differs, reused reference);
* ``exception_agent.*`` (Stage 6) — the latest simulated decision, finding groups and e-mail drafts per invoice.

All statements are constant SQL; the connection is read-only with file access disabled, so the evaluation
labels can never be read. Missing Stage 6 tables raise :class:`SimulationInputError` (the assisted scenario
needs the agent's decisions).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.config.data_access import assert_operational_path


class SimulationInputError(RuntimeError):
    """The warehouse lacks data the simulation needs."""


INVOICE_SQL = """
WITH manual AS (
    SELECT invoice_id,
           count(*) FILTER (WHERE is_manual AND activity = 'Invoice registered') AS registrations,
           count(*) FILTER (WHERE is_manual AND activity = 'Supplier identified') AS supplier_lookups,
           count(*) FILTER (WHERE is_manual AND activity = 'Invoice validated') AS validations,
           count(*) FILTER (WHERE is_manual AND activity = 'PO matched') AS po_matches,
           count(*) FILTER (WHERE is_manual AND activity = 'Goods receipt matched') AS gr_matches,
           count(*) FILTER (WHERE is_manual AND activity IN ('Exception detected', 'Invoice corrected',
                                                             'Internal clarification requested')) AS exception_events,
           count(*) FILTER (WHERE activity = 'Exception detected') AS exceptions_recorded
    FROM silver.process_events GROUP BY invoice_id
),
corr AS (
    SELECT related_invoice_id AS invoice_id, count(*) AS emails FROM silver.emails
    WHERE direction IN ('inbound', 'outbound') AND related_invoice_id IS NOT NULL
      AND category IN ('amount_discrepancy', 'missing_po_clarification', 'general_clarification',
                       'master_data_update', 'bank_details_query', 'vat_discrepancy', 'duplicate_invoice_notification')
    GROUP BY 1
),
inq AS (
    SELECT invoice_id, count(*) AS inquiries FROM (
        SELECT related_invoice_id AS invoice_id FROM silver.emails
        WHERE direction = 'inbound' AND category IN ('payment_status_enquiry', 'overdue_payment_enquiry')
        UNION ALL
        SELECT related_invoice_id FROM silver.support_tickets WHERE category IN ('payment_status', 'blocked_invoice')
    ) WHERE invoice_id IS NOT NULL GROUP BY 1
),
pay AS (
    SELECT invoice_id,
           bool_or(dq_returned) AS payment_returned,
           bool_or(dq_amount_differs_from_invoice) AS payment_amount_differs,
           bool_or(dq_duplicate_payment_reference) AS payment_reference_reused
    FROM silver.payments GROUP BY 1
),
latest AS (
    SELECT recorded_invoice_id AS invoice_id, audit_id, decision, risk_score
    FROM exception_agent.v_latest_assessments WHERE source = 'operational_record'
),
findings AS (
    SELECT audit_id,
           bool_or(check_name = 'duplicate_detection') AS dup_finding,
           bool_or(rule LIKE 'FIN_VAT%' OR rule = 'SUPPLIER_VAT_ID_MISMATCH') AS vat_finding,
           bool_or(check_name IN ('purchase_order_matching', 'goods_receipt_matching')) AS matching_finding,
           bool_or(rule LIKE '%IBAN%' OR rule = 'SUPPLIER_BANK_DETAILS_CHANGED') AS iban_finding,
           bool_or(check_name NOT IN ('payment_controls', 'anomaly_detection') AND blocks_approval) AS prepayment_block
    FROM exception_agent.agent_findings GROUP BY 1
),
drafts AS (SELECT audit_id, count(*) AS drafts FROM exception_agent.agent_email_drafts GROUP BY 1)
SELECT f.invoice_id, f.supplier_id, f.invoice_format, f.currency, f.gross_amount, f.invoice_date, f.is_paid,
       f.duplicate_of_invoice_id, f.has_exception,
       coalesce(m.registrations, 0) AS registrations, coalesce(m.supplier_lookups, 0) AS supplier_lookups,
       coalesce(m.validations, 0) AS validations, coalesce(m.po_matches, 0) AS po_matches,
       coalesce(m.gr_matches, 0) AS gr_matches, coalesce(m.exception_events, 0) AS exception_events,
       coalesce(m.exceptions_recorded, 0) AS exceptions_recorded,
       coalesce(c.emails, 0) AS correspondence_emails, coalesce(q.inquiries, 0) AS status_inquiries,
       coalesce(p.payment_returned, false) AS payment_returned,
       coalesce(p.payment_amount_differs, false) AS payment_amount_differs,
       coalesce(p.payment_reference_reused, false) AS payment_reference_reused,
       l.audit_id, l.decision, l.risk_score,
       coalesce(fd.dup_finding, false) AS dup_finding, coalesce(fd.vat_finding, false) AS vat_finding,
       coalesce(fd.matching_finding, false) AS matching_finding, coalesce(fd.iban_finding, false) AS iban_finding,
       coalesce(fd.prepayment_block, false) AS prepayment_block, coalesce(d.drafts, 0) AS drafts,
       t.receipt_to_registration_hours, t.registration_to_validation_hours, t.validation_to_approval_hours,
       t.approval_to_posting_hours, t.validation_to_posting_hours, t.posting_to_payment_hours,
       t.receipt_to_payment_hours
FROM gold.fact_invoice f
LEFT JOIN manual m USING (invoice_id)
LEFT JOIN corr c USING (invoice_id)
LEFT JOIN inq q USING (invoice_id)
LEFT JOIN pay p USING (invoice_id)
LEFT JOIN latest l USING (invoice_id)
LEFT JOIN findings fd ON fd.audit_id = l.audit_id
LEFT JOIN drafts d ON d.audit_id = l.audit_id
LEFT JOIN gold.invoice_processing_times t USING (invoice_id)
ORDER BY f.invoice_id
"""

GLOBAL_SQL = {
    "months_observed": "SELECT count(DISTINCT date_trunc('month', event_timestamp)) FROM silver.process_events",
    "unlinked_inquiries": (
        "SELECT (SELECT count(*) FROM silver.emails WHERE direction = 'inbound' AND related_invoice_id IS NULL "
        "AND category IN ('payment_status_enquiry', 'overdue_payment_enquiry')) + (SELECT count(*) FROM "
        "silver.support_tickets WHERE related_invoice_id IS NULL AND category IN ('payment_status', 'blocked_invoice'))"),
    "unlinked_correspondence": (
        "SELECT count(*) FROM silver.emails WHERE direction IN ('inbound', 'outbound') AND related_invoice_id IS NULL "
        "AND category IN ('amount_discrepancy', 'missing_po_clarification', 'general_clarification', "
        "'master_data_update', 'bank_details_query', 'vat_discrepancy', 'duplicate_invoice_notification')"),
    "approval_admin_items": (
        "SELECT (SELECT count(*) FROM silver.emails WHERE category = 'approval_reminder') + "
        "(SELECT count(*) FROM silver.support_tickets WHERE category = 'approval_workflow')"),
    "snapshot_date": "SELECT snapshot_date FROM silver.company LIMIT 1",
    "agent_run_id": "SELECT run_id FROM exception_agent.agent_runs ORDER BY finished_at DESC LIMIT 1",
    "stage5_documents": "SELECT count(*) FROM document_intelligence.doc_documents",
    "stage5_completed": (
        "SELECT count(*) FROM document_intelligence.doc_documents "
        "WHERE processing_status IN ('completed', 'completed_with_warnings')"),
}

REQUIRED_TABLES = ("gold.fact_invoice", "silver.process_events", "silver.emails", "silver.support_tickets",
                   "silver.payments", "gold.invoice_processing_times", "exception_agent.v_latest_assessments",
                   "exception_agent.agent_findings", "exception_agent.agent_email_drafts",
                   "exception_agent.agent_runs")


@dataclass
class SimulationInputs:
    invoices: list[dict[str, Any]]
    months_observed: int
    unlinked_inquiries: int
    unlinked_correspondence: int
    approval_admin_items: int
    snapshot_date: date | None
    agent_run_id: str | None
    stage5_documents: int | None = None
    stage5_completed: int | None = None
    source: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Hash of the measured inputs: the same warehouse content gives the same fingerprint."""
        h = hashlib.sha256()
        for inv in self.invoices:
            h.update(repr(sorted(inv.items())).encode())
        h.update(repr((self.months_observed, self.unlinked_inquiries, self.unlinked_correspondence,
                       self.approval_admin_items, str(self.snapshot_date))).encode())
        return h.hexdigest()[:16]


def connect_read_only(db_path: Path, protected_dirs: tuple[Path, ...] = ()) -> duckdb.DuckDBPyConnection:
    db_path = Path(db_path)
    assert_operational_path(db_path, protected_dirs)
    if not db_path.exists():
        raise SimulationInputError(f"DuckDB warehouse not found: {db_path.name}. Run scripts/run_data_pipeline.py.")
    return duckdb.connect(str(db_path), read_only=True,
                          config={"enable_external_access": False, "lock_configuration": True})


def missing_tables(con: duckdb.DuckDBPyConnection) -> list[str]:
    have = {f"{s}.{t}" for s, t in con.execute(
        "SELECT table_schema, table_name FROM information_schema.tables").fetchall()}
    return [t for t in REQUIRED_TABLES if t not in have]


def load_inputs(db_path: Path, protected_dirs: tuple[Path, ...] = ()) -> SimulationInputs:
    con = connect_read_only(db_path, protected_dirs)
    try:
        missing = missing_tables(con)
        if missing:
            raise SimulationInputError(
                "missing tables " + ", ".join(missing) + " — run the Stage 2 pipeline and the Stage 6 agent "
                "(scripts/run_data_pipeline.py --full-refresh, scripts/run_exception_agent.py run)")
        cur = con.execute(INVOICE_SQL)
        cols = [d[0] for d in cur.description]
        invoices = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        g: dict[str, Any] = {}
        for key, sql in GLOBAL_SQL.items():
            try:
                row = con.execute(sql).fetchone()
                g[key] = row[0] if row else None
            except duckdb.CatalogException:
                g[key] = None  # Stage 5 tables are optional
    finally:
        con.close()
    notes = []
    if any(inv["decision"] is None for inv in invoices):
        notes.append("some invoices have no Stage 6 assessment; they are treated as needing human review")
    return SimulationInputs(
        invoices=invoices, months_observed=int(g["months_observed"] or 0),
        unlinked_inquiries=int(g["unlinked_inquiries"] or 0),
        unlinked_correspondence=int(g["unlinked_correspondence"] or 0),
        approval_admin_items=int(g["approval_admin_items"] or 0), snapshot_date=g["snapshot_date"],
        agent_run_id=g["agent_run_id"], stage5_documents=g["stage5_documents"], stage5_completed=g["stage5_completed"],
        source=Path(db_path).name, notes=notes)
