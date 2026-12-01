"""Explainable risk score: the sum of the configured points of every rule that raised a finding, capped at 100.

* Each rule counts once per invoice, however many lines it fired on (no double counting of one problem).
* Every point is attributable: the result lists each rule, its points, severity and the findings behind it.
* The score is a ranking aid for reviewers. It never approves an invoice on its own: approval also requires
  that no finding blocks approval (see decision_engine.py).
"""

from __future__ import annotations

from collections import defaultdict

from transmutiq.agents.config import SEVERITY_ORDER, AgentConfig
from transmutiq.agents.schemas import Finding, RiskAssessment, RiskContribution


def band(score: int, cfg: AgentConfig) -> str:
    t = cfg.thresholds
    if score < t.approve_below:
        return "low"
    if score < t.escalate_at:
        return "medium"
    if score < t.reject_at:
        return "high"
    return "very_high"


def score_findings(findings: list[Finding], cfg: AgentConfig) -> RiskAssessment:
    by_rule: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        by_rule[f.rule].append(f)
    contributions = []
    for rule, items in by_rule.items():
        spec = cfg.rule(rule)
        contributions.append(RiskContribution(
            rule=rule, points=spec.points, severity=spec.severity, finding_ids=[f.finding_id for f in items],
            reason=f"{spec.title} ({len(items)} finding{'s' if len(items) != 1 else ''}, counted once)"))
    contributions.sort(key=lambda c: (-c.points, -SEVERITY_ORDER[c.severity], c.rule))
    raw = sum(c.points for c in contributions)
    score = min(100, raw)
    level = band(score, cfg)
    if contributions:
        top = ", ".join(f"{c.rule} +{c.points}" for c in contributions[:4])
        explanation = (f"Risk score {score}/100 ({level}) = sum of {len(contributions)} rule contribution(s)"
                       f"{' capped at 100' if raw > 100 else ''}: {top}"
                       f"{' ...' if len(contributions) > 4 else ''}.")
    else:
        explanation = "Risk score 0/100 (low): no rule raised a finding."
    return RiskAssessment(score=score, raw_points=raw, band=level, contributions=contributions,
                          explanation=explanation)
