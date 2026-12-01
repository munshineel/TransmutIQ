"""Stage 6 exception-agent actions for the application.

* :func:`run_exception_check` re-runs the existing agent (:func:`transmutiq.agents.pipeline.run_agent`) for one
  recorded invoice with ``reprocess=True``. The new assessment is **appended** (new audit ID, new audit-log event);
  earlier assessments, decisions and reviews are never changed.
* :func:`submit_review` records a simulated human-review decision through
  :func:`transmutiq.agents.human_review.apply_review` (reviewer ID required, override needs a reason, critical
  findings stay visible).

Both only ever produce simulated decisions and e-mail *drafts*: nothing is paid, approved for real or sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from transmutiq.agents.human_review import ReviewError, apply_review
from transmutiq.agents.pipeline import AgentRunOptions, run_agent
from transmutiq.agents.schemas import Decision
from transmutiq.chatbot.schemas import INVOICE_ID_RE
from transmutiq.config.settings import Settings


@dataclass
class CheckOutcome:
    ok: bool
    run_id: str = ""
    audit_id: str | None = None
    decision: str | None = None
    error: str | None = None


def run_exception_check(db_path: Path, invoice_id: str, settings: Settings, *, llm_mode: str = "off",
                        ) -> CheckOutcome:
    if not INVOICE_ID_RE.match(invoice_id or ""):
        return CheckOutcome(False, error="invalid invoice id")
    result = run_agent(AgentRunOptions(db_path=db_path, invoice_ids=[invoice_id], reprocess=True, skip_exports=True,
                                       llm_mode=llm_mode, llm_limit=1), settings)
    if not result.ok:
        return CheckOutcome(False, error=result.error)
    a = result.assessments[0] if result.assessments else None
    return CheckOutcome(True, run_id=result.run_id, audit_id=a.audit_id if a else None,
                        decision=a.decision.decision.value if a else None)


def submit_review(db_path: Path, audit_id: str, reviewer_id: str, decision: str, *, override_reason: str | None,
                  comments: str | None) -> tuple[bool, str]:
    try:
        con = duckdb.connect(str(db_path))
    except duckdb.Error as exc:
        return False, f"database busy or unavailable ({type(exc).__name__}); close other writers and retry"
    try:
        rec = apply_review(con, audit_id, reviewer_id, Decision(decision), override_reason=override_reason,
                           comments=comments)
        return True, f"Review {rec.review_id} recorded: {rec.final_status} (simulated)"
    except (ReviewError, ValueError) as exc:
        return False, str(exc)
    finally:
        con.close()


DECISIONS = [d.value for d in Decision]
