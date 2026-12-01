"""Persistent, append-only audit trail and result tables in DuckDB (schema ``exception_agent``).

* Every assessment and every human review is appended to ``agent_audit_log`` as one event whose
  ``record_hash`` = SHA-256(previous_hash + payload_hash + event metadata): a hash chain. Changing, deleting or
  re-ordering any earlier event breaks :func:`verify_audit_chain`.
* The store exposes no update or delete for audit events; re-running the agent appends new events (a new
  ``run_id``/``audit_id``), it never overwrites old ones. A deliberate ``--full-refresh`` drops the schema and is
  recorded in the run table of the new run.
* Payloads are the serialised assessments with IBANs masked; no API keys or secrets are ever stored.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import duckdb

from transmutiq.agents.duplicate_detection import ProcessedDocument
from transmutiq.agents.schemas import InvoiceAssessment, ReviewRecord

SCHEMA = "exception_agent"
GENESIS = "0" * 64

DDL = [
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_runs (
        run_id VARCHAR PRIMARY KEY, started_at TIMESTAMP, finished_at TIMESTAMP, agent_version VARCHAR,
        config_hash VARCHAR, input_mode VARCHAR, llm_mode VARCHAR, full_refresh BOOLEAN, invoices_assessed INTEGER,
        invoices_skipped INTEGER, approve_simulated INTEGER, flag_for_review INTEGER, reject_simulated INTEGER,
        escalate_to_human INTEGER, config_json VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_assessments (
        audit_id VARCHAR PRIMARY KEY, run_id VARCHAR, invoice_key VARCHAR, source VARCHAR, source_document_id VARCHAR,
        source_reference VARCHAR, recorded_invoice_id VARCHAR, supplier_id VARCHAR, supplier_name VARCHAR,
        invoice_number VARCHAR, currency VARCHAR, gross_amount DECIMAL(18, 2), processed_at TIMESTAMP,
        agent_version VARCHAR, config_hash VARCHAR, risk_score INTEGER, risk_band VARCHAR, decision VARCHAR,
        decision_rule VARCHAR, requires_human_review BOOLEAN, review_priority VARCHAR, finding_count INTEGER,
        critical_finding_count INTEGER, blocking_finding_count INTEGER, explanation_en VARCHAR,
        explanation_de VARCHAR, llm_mode VARCHAR, llm_summary_en VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_findings (
        finding_id VARCHAR, audit_id VARCHAR, run_id VARCHAR, invoice_key VARCHAR, rule VARCHAR, check_name VARCHAR,
        title VARCHAR, severity VARCHAR, expected_value VARCHAR, observed_value VARCHAR, explanation VARCHAR,
        evidence_json VARCHAR, recommended_action VARCHAR, risk_points INTEGER, blocks_approval BOOLEAN,
        critical_control BOOLEAN, hard_reject BOOLEAN, rejectable BOOLEAN, field_name VARCHAR, line_number INTEGER,
        related_records VARCHAR, PRIMARY KEY (audit_id, finding_id))""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_checks (
        audit_id VARCHAR, run_id VARCHAR, invoice_key VARCHAR, check_name VARCHAR, status VARCHAR, detail VARCHAR,
        finding_ids VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_risk_contributions (
        audit_id VARCHAR, run_id VARCHAR, invoice_key VARCHAR, rule VARCHAR, points INTEGER, severity VARCHAR,
        finding_ids VARCHAR, reason VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_match_results (
        audit_id VARCHAR, run_id VARCHAR, invoice_key VARCHAR, match_type VARCHAR, status VARCHAR, po_id VARCHAR,
        po_number VARCHAR, gr_ids VARCHAR, matched_quantity DECIMAL(18, 3), unmatched_quantity DECIMAL(18, 3),
        matched_amount DECIMAL(18, 2), invoice_amount DECIMAL(18, 2), amount_discrepancy DECIMAL(18, 2),
        missing_records VARCHAR, explanation VARCHAR, finding_ids VARCHAR, lines_json VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_email_drafts (
        draft_id VARCHAR, audit_id VARCHAR, run_id VARCHAR, invoice_key VARCHAR, template VARCHAR, language VARCHAR,
        recipient_name VARCHAR, recipient_email VARCHAR, subject VARCHAR, body VARCHAR, english_explanation VARCHAR,
        finding_ids VARCHAR, generated_by VARCHAR, status VARCHAR, editable BOOLEAN, PRIMARY KEY (audit_id, draft_id))""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_review_queue (
        audit_id VARCHAR PRIMARY KEY, run_id VARCHAR, invoice_key VARCHAR, agent_decision VARCHAR, priority VARCHAR,
        status VARCHAR, queued_at TIMESTAMP, last_review_id VARCHAR, final_status VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_reviews (
        review_id VARCHAR PRIMARY KEY, audit_id VARCHAR, invoice_key VARCHAR, reviewer_id VARCHAR,
        reviewer_name VARCHAR, reviewed_at TIMESTAMP, original_decision VARCHAR, human_decision VARCHAR,
        is_override BOOLEAN, override_reason VARCHAR, comments VARCHAR, open_critical_findings VARCHAR,
        final_status VARCHAR)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_processed_documents (
        fingerprint VARCHAR, invoice_key VARCHAR, audit_id VARCHAR, run_id VARCHAR, supplier_id VARCHAR,
        number_key VARCHAR, invoice_date DATE, gross_amount DECIMAL(18, 2), currency VARCHAR, processed_at TIMESTAMP)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.agent_audit_log (
        sequence_no BIGINT PRIMARY KEY, event_id VARCHAR, event_type VARCHAR, audit_id VARCHAR, invoice_key VARCHAR,
        event_at TIMESTAMP, agent_version VARCHAR, payload_json VARCHAR, payload_hash VARCHAR, previous_hash VARCHAR,
        record_hash VARCHAR)""",
]


class AuditIntegrityError(RuntimeError):
    """The audit chain does not verify (an event was changed, removed or re-ordered)."""


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=_json_default)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chain_hash(previous: str, payload_hash: str, event_id: str, event_type: str, audit_id: str, event_at: str) -> str:
    return _sha("|".join([previous, payload_hash, event_id, event_type, audit_id, event_at]))


def ensure_schema(con: duckdb.DuckDBPyConnection) -> None:
    for stmt in DDL:
        con.execute(stmt)


def drop_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")


def _j(value: Any) -> str:
    return canonical(value) if not isinstance(value, str) else value


class AuditStore:
    """Writes Stage 6 results and appends audit events. No method updates or deletes an audit event."""

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        ensure_schema(con)

    # ----------------------------------------------------------------------------------------- audit chain
    def _last(self) -> tuple[int, str]:
        row = self.con.execute(f"SELECT sequence_no, record_hash FROM {SCHEMA}.agent_audit_log "
                               "ORDER BY sequence_no DESC LIMIT 1").fetchone()
        return (int(row[0]), str(row[1])) if row else (0, GENESIS)

    def append_event(self, event_type: str, audit_id: str, invoice_key: str, agent_version: str,
                     payload: dict[str, Any], event_at: datetime) -> str:
        seq, previous = self._last()
        payload_json = canonical(payload)
        payload_hash = _sha(payload_json)
        event_id = f"EVT-{seq + 1:08d}"
        at = event_at.isoformat()
        record = chain_hash(previous, payload_hash, event_id, event_type, audit_id, at)
        self.con.execute(f"INSERT INTO {SCHEMA}.agent_audit_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [seq + 1, event_id, event_type, audit_id, invoice_key, event_at, agent_version, payload_json,
                          payload_hash, previous, record])
        return event_id

    # ---------------------------------------------------------------------------------------- assessments
    def save_assessment(self, a: InvoiceAssessment) -> None:
        con, sch = self.con, SCHEMA
        crit = sum(1 for f in a.findings if f.critical_control)
        block = sum(1 for f in a.findings if f.blocks_approval)
        con.execute(f"INSERT INTO {sch}.agent_assessments VALUES ({', '.join(['?'] * 28)})", [
            a.audit_id, a.run_id, a.invoice_key, a.source.value, a.source_document_id, a.source_reference,
            a.recorded_invoice_id, a.supplier_id, a.supplier_name, a.invoice_number, a.currency, a.gross_amount,
            a.processed_at, a.agent_version, a.config_hash, a.risk.score, a.risk.band, a.decision.decision.value,
            a.decision.decision_rule, a.decision.requires_human_review, a.decision.review_priority, len(a.findings),
            crit, block, a.decision.explanation_en, a.decision.explanation_de, a.narrative.mode,
            a.narrative.summary_en])
        if a.findings:
            con.executemany(f"INSERT INTO {sch}.agent_findings VALUES ({', '.join(['?'] * 21)})", [[
                f.finding_id, a.audit_id, a.run_id, a.invoice_key, f.rule, f.check, f.title, f.severity.value,
                f.expected_value, f.observed_value, f.explanation, _j([e.model_dump(mode="json") for e in f.evidence]),
                f.recommended_action, f.risk_points, f.blocks_approval, f.critical_control, f.hard_reject,
                f.rejectable, f.field_name, f.line_number, _j(f.related_records)] for f in a.findings])
        con.executemany(f"INSERT INTO {sch}.agent_checks VALUES (?, ?, ?, ?, ?, ?, ?)", [[
            a.audit_id, a.run_id, a.invoice_key, c.check, c.status.value, c.detail, _j(c.finding_ids)] for c in a.checks])
        if a.risk.contributions:
            con.executemany(f"INSERT INTO {sch}.agent_risk_contributions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [[
                a.audit_id, a.run_id, a.invoice_key, c.rule, c.points, c.severity.value, _j(c.finding_ids), c.reason]
                for c in a.risk.contributions])
        if a.matches:
            con.executemany(f"INSERT INTO {sch}.agent_match_results VALUES ({', '.join(['?'] * 17)})", [[
                a.audit_id, a.run_id, a.invoice_key, m.match_type, m.status.value, m.po_id, m.po_number, _j(m.gr_ids),
                m.matched_quantity, m.unmatched_quantity, m.matched_amount, m.invoice_amount, m.amount_discrepancy,
                _j(m.missing_records), m.explanation, _j(m.finding_ids),
                _j([ln.model_dump(mode="json") for ln in m.lines])] for m in a.matches])
        if a.email_drafts:
            con.executemany(f"INSERT INTO {sch}.agent_email_drafts VALUES ({', '.join(['?'] * 15)})", [[
                d.draft_id, a.audit_id, a.run_id, d.invoice_key, d.template, d.language, d.recipient_name,
                d.recipient_email, d.subject, d.body, d.english_explanation, _j(d.finding_ids), d.generated_by,
                d.status, d.editable] for d in a.email_drafts])
        if a.decision.requires_human_review:
            con.execute(f"INSERT INTO {sch}.agent_review_queue VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL, NULL)",
                        [a.audit_id, a.run_id, a.invoice_key, a.decision.decision.value, a.decision.review_priority,
                         a.processed_at])
        self.append_event("assessment", a.audit_id, a.invoice_key, a.agent_version,
                          json.loads(a.model_dump_json()), a.processed_at)

    def register_document(self, doc: ProcessedDocument, run_id: str, at: datetime) -> None:
        self.con.execute(f"INSERT INTO {SCHEMA}.agent_processed_documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [doc.fingerprint, doc.invoice_key, doc.audit_id, run_id, doc.supplier_id, doc.number_key,
                          doc.invoice_date, doc.gross_amount, doc.currency, at])

    def processed_documents(self) -> list[ProcessedDocument]:
        rows = self.con.execute(f"SELECT invoice_key, fingerprint, supplier_id, number_key, invoice_date, gross_amount, "
                                f"currency, audit_id FROM {SCHEMA}.agent_processed_documents d "
                                f"ORDER BY (SELECT min(sequence_no) FROM {SCHEMA}.agent_audit_log l "
                                "WHERE l.audit_id = d.audit_id), processed_at, invoice_key").fetchall()
        return [ProcessedDocument(*r) for r in rows]

    def assessed_keys(self) -> set[str]:
        return {r[0] for r in self.con.execute(f"SELECT DISTINCT invoice_key FROM {SCHEMA}.agent_assessments").fetchall()}

    def unique_run_id(self, run_id: str) -> str:
        """``run_id``, or ``run_id-2``, ``-3`` ... if an earlier run already used it."""
        used = {r[0] for r in self.con.execute(f"SELECT run_id FROM {SCHEMA}.agent_runs WHERE run_id LIKE ?",
                                               [run_id + "%"]).fetchall()}
        candidate, n = run_id, 1
        while candidate in used:
            n += 1
            candidate = f"{run_id}-{n}"
        return candidate

    def save_run(self, row: dict[str, Any]) -> None:
        cols = ["run_id", "started_at", "finished_at", "agent_version", "config_hash", "input_mode", "llm_mode",
                "full_refresh", "invoices_assessed", "invoices_skipped", "approve_simulated", "flag_for_review",
                "reject_simulated", "escalate_to_human", "config_json"]
        self.con.execute(f"INSERT INTO {SCHEMA}.agent_runs VALUES ({', '.join(['?'] * len(cols))})",
                         [row[c] for c in cols])

    # ---------------------------------------------------------------------------------------------- reviews
    def save_review(self, r: ReviewRecord, agent_version: str) -> None:
        self.con.execute(f"INSERT INTO {SCHEMA}.agent_reviews VALUES ({', '.join(['?'] * 13)})", [
            r.review_id, r.audit_id, r.invoice_key, r.reviewer_id, r.reviewer_name, r.reviewed_at,
            r.original_decision.value, r.human_decision.value, r.is_override, r.override_reason, r.comments,
            _j(r.open_critical_findings), r.final_status])
        self.con.execute(f"UPDATE {SCHEMA}.agent_review_queue SET status = 'reviewed', last_review_id = ?, "
                         "final_status = ? WHERE audit_id = ?", [r.review_id, r.final_status, r.audit_id])
        self.append_event("human_review", r.audit_id, r.invoice_key, agent_version,
                          json.loads(r.model_dump_json()), r.reviewed_at)


def verify_audit_chain(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Recompute every hash; raise AuditIntegrityError at the first broken link."""
    rows = con.execute(f"SELECT sequence_no, event_id, event_type, audit_id, event_at, payload_json, payload_hash, "
                       f"previous_hash, record_hash FROM {SCHEMA}.agent_audit_log ORDER BY sequence_no").fetchall()
    previous = GENESIS
    for expected_seq, (seq, event_id, etype, audit_id, event_at, payload, phash, prev, rhash) in enumerate(rows, 1):
        if seq != expected_seq:
            raise AuditIntegrityError(f"sequence gap at {expected_seq} (found {seq})")
        if _sha(payload) != phash:
            raise AuditIntegrityError(f"{event_id}: payload hash mismatch (payload modified)")
        if prev != previous:
            raise AuditIntegrityError(f"{event_id}: previous-hash mismatch (event removed or re-ordered)")
        at = event_at.replace(tzinfo=UTC).isoformat() if event_at.tzinfo is None else event_at.isoformat()
        candidates = {chain_hash(prev, phash, event_id, etype, audit_id, at),
                      chain_hash(prev, phash, event_id, etype, audit_id, event_at.isoformat())}
        if rhash not in candidates:
            raise AuditIntegrityError(f"{event_id}: record hash mismatch (metadata modified)")
        previous = rhash
    return {"events": len(rows), "last_hash": previous, "valid": True}
