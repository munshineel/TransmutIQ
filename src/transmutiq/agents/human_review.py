"""Human review of agent decisions (simulated approvals, rejections and overrides).

Rules:
* Only assessments in the review queue can be reviewed; the reviewer must be identified (not the agent).
* A human decision that differs from the agent's decision is an override and needs a reason.
* The original findings and decision are never changed: the review is a new, hash-chained audit event.
* Critical-control findings stay visible: approving an invoice that has one records them as
  ``open_critical_findings`` and sets the final status ``approved_simulated_with_open_critical_findings``.
* Nothing is paid or sent; every final status is simulated.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import duckdb

from transmutiq.agents.audit import SCHEMA, AuditStore
from transmutiq.agents.schemas import Decision, ReviewRecord

FINAL_STATUS = {
    Decision.APPROVE_SIMULATED: "approved_simulated",
    Decision.REJECT_SIMULATED: "rejected_simulated",
    Decision.FLAG_FOR_REVIEW: "kept_on_hold",
    Decision.ESCALATE_TO_HUMAN: "escalated_further",
}
RESERVED_REVIEWERS = {"", "agent", "system", "llm", "groq", "mock", "transmutiq"}


class ReviewError(ValueError):
    """The review request violates the review rules."""


def pending_reviews(con: duckdb.DuckDBPyConnection, limit: int = 50) -> list[dict]:
    cur = con.execute(f"SELECT q.audit_id, q.invoice_key, q.agent_decision, q.priority, q.queued_at, a.risk_score, "
                      f"a.supplier_name, a.invoice_number FROM {SCHEMA}.agent_review_queue q "
                      f"JOIN {SCHEMA}.agent_assessments a USING (audit_id) WHERE q.status = 'pending' "
                      "ORDER BY CASE q.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, "
                      "a.risk_score DESC, q.audit_id LIMIT ?", [limit])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def apply_review(con: duckdb.DuckDBPyConnection, audit_id: str, reviewer_id: str, human_decision: Decision | str, *,
                 reviewer_name: str | None = None, override_reason: str | None = None, comments: str | None = None,
                 reviewed_at: datetime | None = None) -> ReviewRecord:
    store = AuditStore(con)
    human_decision = Decision(human_decision)
    if reviewer_id is None or reviewer_id.strip().lower() in RESERVED_REVIEWERS:
        raise ReviewError("a human reviewer id is required (the agent or an LLM cannot review)")
    row = con.execute(f"SELECT q.agent_decision, q.status, q.invoice_key, a.agent_version FROM {SCHEMA}.agent_review_queue q "
                      f"JOIN {SCHEMA}.agent_assessments a USING (audit_id) WHERE q.audit_id = ?", [audit_id]).fetchone()
    if row is None:
        raise ReviewError(f"{audit_id} is not in the review queue (approved invoices need no review)")
    agent_decision, status, invoice_key, agent_version = Decision(row[0]), row[1], row[2], row[3]
    if status != "pending":
        raise ReviewError(f"{audit_id} was already reviewed; a new agent run creates a new assessment to review")
    is_override = human_decision is not agent_decision
    if is_override and not (override_reason and override_reason.strip()):
        raise ReviewError("an override (human decision differs from the agent decision) needs an override reason")
    critical = [r[0] for r in con.execute(
        f"SELECT finding_id || ' ' || rule FROM {SCHEMA}.agent_findings WHERE audit_id = ? AND critical_control "
        "ORDER BY finding_id", [audit_id]).fetchall()]
    final = FINAL_STATUS[human_decision]
    if human_decision is Decision.APPROVE_SIMULATED and critical:
        final = "approved_simulated_with_open_critical_findings"
    at = reviewed_at or datetime.now(UTC).replace(tzinfo=None)
    review_id = "REV-" + hashlib.sha256(json.dumps([audit_id, reviewer_id, at.isoformat()]).encode()).hexdigest()[:14].upper()
    record = ReviewRecord(review_id=review_id, audit_id=audit_id, invoice_key=invoice_key, reviewer_id=reviewer_id.strip(),
                          reviewer_name=reviewer_name, reviewed_at=at, original_decision=agent_decision,
                          human_decision=human_decision, is_override=is_override,
                          override_reason=override_reason.strip() if override_reason else None, comments=comments,
                          open_critical_findings=critical if human_decision is Decision.APPROVE_SIMULATED else [],
                          final_status=final)
    store.save_review(record, agent_version)
    return record
