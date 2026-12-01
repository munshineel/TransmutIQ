"""Deterministic decision rules. The same findings and configuration always give the same decision.

Precedence (the first rule that applies wins):

1. ``critical_control_failed``   any critical-control finding (unknown/blocked supplier, IBAN changed or
                                  invalid in the master, identity conflict) -> ESCALATE_TO_HUMAN
2. ``hard_reject_rule``          a hard-reject finding (exact duplicate, same document, unreadable document)
                                  -> REJECT_SIMULATED
3. ``score_reject_threshold``    score >= reject_at and at least one supplier-correctable finding
                                  -> REJECT_SIMULATED
4. ``score_escalation_threshold`` score >= escalate_at -> ESCALATE_TO_HUMAN
5. ``blocking_finding``          any finding that blocks approval -> FLAG_FOR_REVIEW
6. ``missing_evidence``          a check needed for approval could not be performed -> FLAG_FOR_REVIEW
7. ``score_review_threshold``    score >= approve_below -> FLAG_FOR_REVIEW
8. ``all_controls_passed``       otherwise -> APPROVE_SIMULATED

No LLM output is an input to this function, so an LLM can never approve an invoice or override a failed control.
Every decision except APPROVE_SIMULATED goes to the human review queue; all decisions are simulated.
"""

from __future__ import annotations

from transmutiq.agents.config import AgentConfig
from transmutiq.agents.schemas import CheckResult, CheckStatus, Decision, DecisionResult, Finding, RiskAssessment

#: Checks whose result must be available before an invoice can be approved.
APPROVAL_EVIDENCE = ("supplier_identity", "financial_validation", "purchase_order_matching",
                     "goods_receipt_matching", "three_way_matching", "duplicate_detection")

DE_DECISION = {
    Decision.APPROVE_SIMULATED: "Freigabe (simuliert)",
    Decision.FLAG_FOR_REVIEW: "Zur Prüfung markiert",
    Decision.REJECT_SIMULATED: "Ablehnung (simuliert)",
    Decision.ESCALATE_TO_HUMAN: "Eskalation an einen Menschen",
}


def decide(findings: list[Finding], risk: RiskAssessment, checks: list[CheckResult], cfg: AgentConfig) -> DecisionResult:
    t = cfg.thresholds
    critical = [f for f in findings if f.critical_control]
    hard = [f for f in findings if f.hard_reject]
    rejectable = [f for f in findings if f.rejectable]
    blocking = [f for f in findings if f.blocks_approval]
    unevaluable = [c for c in checks if c.check in APPROVAL_EVIDENCE and c.status is CheckStatus.NOT_EVALUABLE]
    score = risk.score
    if critical:
        decision, rule = Decision.ESCALATE_TO_HUMAN, "critical_control_failed"
        reasons = [f"{f.rule}: {f.title}" for f in critical]
    elif hard:
        decision, rule = Decision.REJECT_SIMULATED, "hard_reject_rule"
        reasons = [f"{f.rule}: {f.title}" for f in hard]
    elif score >= t.reject_at and rejectable:
        decision, rule = Decision.REJECT_SIMULATED, "score_reject_threshold"
        reasons = [f"score {score} >= reject_at {t.reject_at}"] + [f"{f.rule}: {f.title}" for f in rejectable]
    elif score >= t.escalate_at:
        decision, rule = Decision.ESCALATE_TO_HUMAN, "score_escalation_threshold"
        reasons = [f"score {score} >= escalate_at {t.escalate_at}"]
    elif blocking:
        decision, rule = Decision.FLAG_FOR_REVIEW, "blocking_finding"
        reasons = [f"{f.rule}: {f.title}" for f in blocking]
    elif unevaluable:
        decision, rule = Decision.FLAG_FOR_REVIEW, "missing_evidence"
        reasons = [f"{c.check}: {c.detail}" for c in unevaluable]
    elif score >= t.approve_below:
        decision, rule = Decision.FLAG_FOR_REVIEW, "score_review_threshold"
        reasons = [f"score {score} >= approve_below {t.approve_below}"]
    else:
        decision, rule = Decision.APPROVE_SIMULATED, "all_controls_passed"
        reasons = [f"no blocking finding, all approval evidence available, score {score} < {t.approve_below}"]
    reasons = list(dict.fromkeys(reasons))
    if decision is Decision.ESCALATE_TO_HUMAN:
        priority = "urgent" if critical else "high"
    elif decision is Decision.APPROVE_SIMULATED:
        priority = "none"
    else:
        priority = "normal"
    explanation_en = (f"{decision.value} (rule '{rule}', risk score {score}/100). Reasons: " + "; ".join(reasons[:6])
                      + (" ..." if len(reasons) > 6 else "") + ". Simulated decision: no payment or e-mail is executed.")
    explanation_de = (f"{DE_DECISION[decision]} (Regel '{rule}', Risikowert {score}/100). Gründe: "
                      + "; ".join(reasons[:6]) + (" ..." if len(reasons) > 6 else "")
                      + ". Simulierte Entscheidung: Es wird keine Zahlung ausgelöst und keine E-Mail versendet.")
    return DecisionResult(decision=decision, decision_rule=rule, reasons=reasons,
                          requires_human_review=decision is not Decision.APPROVE_SIMULATED,
                          review_priority=priority, explanation_en=explanation_en, explanation_de=explanation_de)
