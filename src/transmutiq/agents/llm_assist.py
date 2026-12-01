"""Optional LLM narrative for reviewers (Groq or the deterministic mock). Advisory text only.

The LLM is called *after* the deterministic decision has been made and receives a redacted summary of the
findings (IBANs, VAT IDs, e-mail addresses and phone numbers replaced by placeholders). Its answer is stored in
``InvoiceAssessment.narrative`` and is never read by the decision engine, the risk score, the findings, the
master data, the audit chain or any SQL. With no Groq key the agent runs fully offline (mode 'off' or 'mock').
"""

from __future__ import annotations

import time

from pydantic import BaseModel, Field

from transmutiq.agents.schemas import DecisionResult, Finding, LlmNarrative
from transmutiq.document_intelligence.llm_assist import redact
from transmutiq.integrations.llm_provider import LLMError, LLMProvider

SYSTEM_PROMPT = (
    "You assist accounts-payable reviewers at a (fictional) German manufacturer. You receive the deterministic "
    "findings and the decision of a rule-based invoice control system. Explain them in plain English for a human "
    "reviewer. You cannot change, soften or override the decision or any finding, you cannot approve invoices, and "
    "you must not suggest paying an invoice whose controls failed. Do not invent facts that are not in the input. "
    "Placeholders such as [IBAN] are redacted data."
)


class NarrativeResponse(BaseModel):
    summary_en: str = Field(description="Two or three sentences summarising the exceptions for a reviewer")
    reviewer_notes_en: str = Field(description="What the reviewer should verify first, as short sentences")


def build_prompt(invoice_key: str, findings: list[Finding], decision: DecisionResult) -> tuple[str, int]:
    lines = [f"Invoice: {invoice_key}", f"Decision (fixed, simulated): {decision.decision.value} "
             f"by rule {decision.decision_rule}", "Findings:"]
    for f in findings[:25]:
        lines.append(f"- [{f.severity.value}] {f.rule}: {f.explanation}")
    if not findings:
        lines.append("- none")
    return redact("\n".join(lines))


class NarrativeWriter:
    def __init__(self, provider: LLMProvider | None, mode: str, *, max_calls: int = 10,
                 min_interval_seconds: float = 0.0) -> None:
        self.provider, self.mode = provider, mode
        self.max_calls, self.min_interval = max_calls, min_interval_seconds
        self.calls = 0
        self._last = 0.0

    def write(self, invoice_key: str, findings: list[Finding], decision: DecisionResult) -> LlmNarrative:
        if self.mode == "off" or self.provider is None:
            return LlmNarrative(mode="off")
        out = LlmNarrative(mode=self.mode, provider=self.provider.name, model=self.provider.model)
        if self.calls >= self.max_calls:
            out.error = f"call limit {self.max_calls} reached; narrative skipped"
            return out
        prompt, redactions = build_prompt(invoice_key, findings, decision)
        out.characters_sent, out.redactions = len(prompt), redactions
        wait = self.min_interval - (time.monotonic() - self._last)
        if self._last and wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        self.calls += 1
        try:
            response = self.provider.complete_structured(prompt, NarrativeResponse, system=SYSTEM_PROMPT,
                                                         temperature=0.0, max_tokens=600)
        except LLMError as exc:
            out.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            return out
        out.summary_en = response.summary_en[:1500]
        out.reviewer_notes_en = response.reviewer_notes_en[:1500]
        return out
