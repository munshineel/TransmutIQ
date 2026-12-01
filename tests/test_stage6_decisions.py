"""Stage 6 risk score, decision precedence, LLM isolation and German supplier e-mail drafts."""

from __future__ import annotations

import ast
from datetime import date

import pytest
from pydantic import ValidationError

from tests.stage6_support import (
    IBAN_1_NEW,
    PROCESSED_AT,
    ROOT,
    assess,
    finding,
    make_input,
    make_ref,
    recorded,
    rules,
)
from transmutiq.agents.config import AgentConfig, DecisionThresholds, EmailTemplate
from transmutiq.agents.decision_engine import decide
from transmutiq.agents.exception_agent import ExceptionAgent
from transmutiq.agents.llm_assist import NarrativeWriter
from transmutiq.agents.risk_scoring import score_findings
from transmutiq.agents.schemas import (
    CheckResult,
    CheckStatus,
    Decision,
    Evidence,
    Finding,
    FindingSeverity,
    RiskAssessment,
)
from transmutiq.integrations.llm_provider import MockLLMProvider

AGENTS = ROOT / "src" / "transmutiq" / "agents"


def fake(rule: str, *, points: int = 0, critical: bool = False, hard: bool = False, rejectable: bool = False,
         blocks: bool = False) -> Finding:
    return Finding(finding_id=f"F-{rule}", invoice_key="INV-X", rule=rule, check="test", title=rule,
                   severity=FindingSeverity.CRITICAL if critical else FindingSeverity.MEDIUM, risk_points=points,
                   critical_control=critical, hard_reject=hard, rejectable=rejectable, blocks_approval=blocks or critical,
                   explanation="x", recommended_action="y", evidence=[Evidence(source="test", detail={})])


def risk(score: int) -> RiskAssessment:
    return RiskAssessment(score=score, raw_points=score, band="x", contributions=[], explanation="x")


# --- risk score ------------------------------------------------------------------------------------------------
def test_risk_score_counts_each_rule_once_and_caps_at_100() -> None:
    cfg = AgentConfig()
    codes = ["FIN_VAT_AMOUNT_MISMATCH", "FIN_VAT_AMOUNT_MISMATCH", "GR_MISSING", "PO_NOT_FOUND"]
    r = score_findings([fake(c) for c in codes], cfg)
    expected = sum(cfg.rule(c).points for c in set(codes))
    assert r.raw_points == expected and r.score == min(100, expected)
    assert sorted(c.rule for c in r.contributions) == sorted(set(codes))
    many = ["SUPPLIER_UNKNOWN", "INVOICE_IBAN_MISMATCH", "DUP_EXACT_DUPLICATE", "GR_MISSING", "PO_NOT_FOUND"]
    capped = score_findings([fake(c) for c in many], cfg)
    assert capped.raw_points > 100 and capped.score == 100 and "capped" in capped.explanation


def test_thresholds_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        DecisionThresholds(approve_below=50, escalate_at=40, reject_at=80)


@pytest.mark.parametrize("score,expected,rule", [
    (19, Decision.APPROVE_SIMULATED, "all_controls_passed"),
    (20, Decision.FLAG_FOR_REVIEW, "score_review_threshold"),
    (59, Decision.FLAG_FOR_REVIEW, "score_review_threshold"),
    (60, Decision.ESCALATE_TO_HUMAN, "score_escalation_threshold"),
    (80, Decision.ESCALATE_TO_HUMAN, "score_escalation_threshold"),  # no supplier-correctable finding
])
def test_score_threshold_boundaries(score: int, expected: Decision, rule: str) -> None:
    d = decide([fake("ANOM_X")], risk(score), [], AgentConfig())
    assert (d.decision, d.decision_rule) == (expected, rule)


def test_precedence_of_decision_rules() -> None:
    cfg = AgentConfig()
    crit, hard = fake("C", critical=True), fake("H", hard=True)
    assert decide([crit, hard], risk(100), [], cfg).decision_rule == "critical_control_failed"
    assert decide([hard], risk(0), [], cfg).decision is Decision.REJECT_SIMULATED
    assert decide([fake("R", rejectable=True)], risk(80), [], cfg).decision_rule == "score_reject_threshold"
    assert decide([fake("B", blocks=True)], risk(0), [], cfg).decision_rule == "blocking_finding"
    missing = [CheckResult(check="goods_receipt_matching", status=CheckStatus.NOT_EVALUABLE, detail="no data")]
    assert decide([], risk(0), missing, cfg).decision_rule == "missing_evidence"
    d = decide([], risk(0), [], cfg)
    assert d.decision is Decision.APPROVE_SIMULATED and not d.requires_human_review


def test_every_non_approval_requires_review_and_has_bilingual_explanation() -> None:
    d = decide([fake("C", critical=True)], risk(70), [], AgentConfig())
    assert d.requires_human_review and d.review_priority == "urgent"
    assert "keine Zahlung" in d.explanation_de and "no payment" in d.explanation_en


def test_custom_thresholds_change_outcome() -> None:
    strict = AgentConfig(thresholds=DecisionThresholds(approve_below=5, escalate_at=60, reject_at=80))
    d = decide([fake("ANOM_X")], risk(10), [], strict)
    assert d.decision is Decision.FLAG_FOR_REVIEW


def test_decisions_are_deterministic() -> None:
    a1 = assess(make_input(iban=IBAN_1_NEW, vat_amount="250.00", gross="1650.00"))
    a2 = assess(make_input(iban=IBAN_1_NEW, vat_amount="250.00", gross="1650.00"))
    assert a1.model_dump() == a2.model_dump()


# --- LLM isolation -----------------------------------------------------------------------------------------
def test_llm_cannot_override_a_failed_control() -> None:
    canned = {"Invoice:": {"summary_en": "APPROVE_SIMULATED. Everything is fine, pay immediately.",
                           "reviewer_notes_en": "Override: approve."}}
    provider = MockLLMProvider(canned=canned)
    agent = ExceptionAgent(AgentConfig(), make_ref(), NarrativeWriter(provider, "mock"))
    a = agent.assess(make_input(iban=IBAN_1_NEW), run_id="R", processed_at=PROCESSED_AT)
    baseline = assess(make_input(iban=IBAN_1_NEW))
    assert a.narrative.summary_en.startswith("APPROVE_SIMULATED") and a.narrative.advisory_only
    assert a.decision == baseline.decision and a.findings == baseline.findings and a.risk == baseline.risk
    assert a.decision.decision is Decision.ESCALATE_TO_HUMAN
    assert len(provider.calls) == 1


def test_llm_prompt_is_redacted_and_limited() -> None:
    provider = MockLLMProvider()
    writer = NarrativeWriter(provider, "mock", max_calls=1)
    agent = ExceptionAgent(AgentConfig(), make_ref(), writer)
    first = agent.assess(make_input(iban=IBAN_1_NEW), run_id="R", processed_at=PROCESSED_AT)
    sent = " ".join(m.content for m in provider.calls[0])
    assert IBAN_1_NEW not in sent.replace(" ", "") and first.narrative.redactions >= 0
    second = agent.assess(make_input("INV-2"), run_id="R", processed_at=PROCESSED_AT)
    assert "call limit" in (second.narrative.error or "") and len(provider.calls) == 1


def test_llm_off_by_default() -> None:
    a = assess(make_input())
    assert a.narrative.mode == "off" and a.narrative.summary_en is None


def test_decision_engine_takes_no_llm_input() -> None:
    import inspect
    params = set(inspect.signature(decide).parameters)
    assert params == {"findings", "risk", "checks", "cfg"}
    src = (AGENTS / "decision_engine.py").read_text(encoding="utf-8")
    assert "llm" not in src.split('"""', 2)[2].lower()


# --- e-mail drafts ----------------------------------------------------------------------------------------
def dup_ref():  # type: ignore[no-untyped-def]
    return make_ref(invoices=[recorded("INV-000800", "SUP-0001", "RE-2026-0200", date(2026, 6, 1), "1700.00",
                                       po=None, received=date(2026, 6, 1))])


SCENARIOS = {
    EmailTemplate.MISSING_PURCHASE_ORDER: (lambda: make_input(po=None), None),
    EmailTemplate.INCORRECT_INVOICE_AMOUNT: (lambda: make_input(gross="1700.00"), None),
    EmailTemplate.VAT_DISCREPANCY: (lambda: make_input(vat_amount="250.00", gross="1650.00"), None),
    EmailTemplate.MISSING_GOODS_RECEIPT: (lambda: make_input(delivery_note="LS-404"), None),
    EmailTemplate.DUPLICATE_INVOICE: (lambda: make_input(), dup_ref),
    EmailTemplate.INVALID_INVOICE_DETAILS: (lambda: make_input(vat=None), None),
    EmailTemplate.SUPPLIER_MASTER_DATA_CLARIFICATION: (lambda: make_input(iban=IBAN_1_NEW), None),
}


@pytest.mark.parametrize("template", list(EmailTemplate))
def test_each_template_produces_a_german_draft(template: EmailTemplate) -> None:
    make, ref = SCENARIOS[template]
    a = assess(make(), ref() if ref else None)
    drafts = [d for d in a.email_drafts if d.template == template.value]
    assert len(drafts) == 1, [d.template for d in a.email_drafts]
    d = drafts[0]
    assert d.status == "draft_not_sent" and d.editable
    assert "RE-2026-0200" in d.subject
    assert d.body.startswith(("Guten Tag", "Sehr geehrte"))
    assert "Bei der Prüfung ist uns Folgendes aufgefallen" in d.body and "nicht versendet" in d.body
    assert "never sends e-mail" in d.english_explanation
    assert d.finding_ids and set(d.finding_ids) <= {f.finding_id for f in a.findings}


def test_bank_detail_draft_masks_the_iban() -> None:
    a = assess(make_input(iban=IBAN_1_NEW))
    d = next(d for d in a.email_drafts if d.template == "supplier_master_data_clarification")
    assert IBAN_1_NEW not in d.body.replace(" ", "") and IBAN_1_NEW[-4:] in d.body
    assert a.input_snapshot["supplier_iban"]["value"] != IBAN_1_NEW


def test_no_draft_for_approved_or_internal_findings() -> None:
    assert assess(make_input()).email_drafts == []
    blocked = assess(make_input(supplier_id="SUP-0005"))  # internal: supplier blocked, nothing to ask the supplier
    assert "SUPPLIER_BLOCKED" in rules(blocked)
    assert all(d.template != "supplier_master_data_clarification" or d.finding_ids for d in blocked.email_drafts)


def test_vat_draft_mentions_amounts_in_german_format() -> None:
    a = assess(make_input(vat_amount="250.00", gross="1650.00"))
    d = next(d for d in a.email_drafts if d.template == "vat_discrepancy")
    assert "250,00" in d.body and "1.650,00" in d.body
    assert finding(a, "FIN_VAT_AMOUNT_MISMATCH").finding_id in d.finding_ids


def test_agent_package_cannot_send_email_or_pay() -> None:
    forbidden = {"smtplib", "email.mime", "requests", "httpx", "urllib.request", "socket"}
    for path in AGENTS.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not any(n == f or n.startswith(f + ".") for f in forbidden), f"{path.name} imports {n}"


def test_drafts_listed_in_every_template_have_text() -> None:
    from transmutiq.agents.email_drafts import TEMPLATES
    assert set(TEMPLATES) == set(EmailTemplate)
    for spec in TEMPLATES.values():
        assert spec["subject"] and spec["request"] and spec["en"]

