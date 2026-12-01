"""Optional LLM help for the chatbot (Groq, or the deterministic mock provider). Advisory only.

Two narrow uses, both validated before anything is accepted:

1. **Intent fallback** — only when the deterministic rules return ``unknown_intent``. The LLM must pick an
   :class:`Intent` and quote ``evidence`` from the user's message; any invoice or supplier reference it returns must
   occur verbatim in the message and is then re-parsed by the deterministic extractor. Otherwise the answer is
   discarded and the message stays ``unknown_intent``.
2. **Rephrasing** — the LLM may reword the deterministic answer. The rewording is accepted only if every number,
   date and identifier in it also occurs in the deterministic answer, every identifier of the deterministic answer
   is kept, the simulated-decision notice survives and the language is unchanged. Otherwise the deterministic text
   is returned.

The LLM never sees or writes SQL, never receives evaluation labels, cannot change a retrieved value and is never needed:
with no key the chatbot runs fully offline (mode ``off``). Mode ``mock`` uses the project's deterministic
:class:`MockLLMProvider`, mainly to exercise these validation paths in tests.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, ValidationError

from transmutiq.chatbot.entity_extractor import SupplierMatcher, extract_entities
from transmutiq.chatbot.language import detect_language, normalize
from transmutiq.chatbot.schemas import ClassificationMethod, ClassifiedIntent, Entities, Intent, Language
from transmutiq.document_intelligence.llm_assist import redact
from transmutiq.integrations.llm_provider import LLMError, LLMProvider

INTENT_SYSTEM_PROMPT = (
    "You classify questions to an accounts-payable assistant of a fictional German manufacturer. Choose exactly one "
    "intent from the allowed list, or unknown_intent if none fits. Quote the words of the question that support "
    "your choice in 'evidence' (copy them exactly). Copy an invoice or supplier reference only if it appears "
    "literally in the question; never invent one. Do not answer the question and do not write SQL."
)
REPHRASE_SYSTEM_PROMPT = (
    "You rewrite an accounts-payable assistant's answer so it reads naturally, in the same language. Keep every "
    "fact exactly: do not add, remove or change any number, date, amount, identifier, status or name, and do not add "
    "information that is not in the answer. Keep any notice that a decision is simulated. Return only the rewritten "
    "answer."
)

_FACT_TOKEN = re.compile(r"[A-Z]{2,4}-[A-Z0-9-]*\d[A-Z0-9-]*|\d[\d.,/:-]*\d|\d", re.IGNORECASE)
_ID_TOKEN = re.compile(r"\b(?:INV-\d{6}|SUP-\d{4}|PO-\d{6}|GR-\d{6}|PR-\d{4}-\d{3})\b")
_SIMULATED = re.compile(r"simul", re.IGNORECASE)


class LlmIntent(BaseModel):
    intent: Intent
    evidence: str = Field(max_length=200, description="Exact words copied from the question")
    invoice_reference: str | None = Field(default=None, max_length=40)
    supplier_reference: str | None = Field(default=None, max_length=80)


class LlmRephrase(BaseModel):
    text: str = Field(max_length=4000)


def fact_tokens(text: str) -> set[str]:
    return {t.rstrip(".,").casefold() for t in _FACT_TOKEN.findall(text)}


def verify_rephrase(original: str, candidate: str, lang: Language) -> str | None:
    """``None`` if ``candidate`` is a faithful rewording of ``original``, else the reason for rejecting it."""
    if not candidate.strip():
        return "empty"
    extra = fact_tokens(candidate) - fact_tokens(original)
    if extra:
        return f"introduced facts not in the retrieved data: {sorted(extra)[:5]}"
    lost = set(_ID_TOKEN.findall(original)) - set(_ID_TOKEN.findall(candidate))
    if lost:
        return f"dropped identifiers: {sorted(lost)[:5]}"
    if _SIMULATED.search(original) and not _SIMULATED.search(candidate):
        return "dropped the simulated-decision notice"
    detected = detect_language(candidate)
    if detected is not None and detected is not lang:
        return "changed the language"
    if len(candidate) > 2 * len(original) + 200:
        return "too long"
    return None


class ChatbotLlm:
    """Wraps an :class:`LLMProvider` with a call budget and the validations described above."""

    def __init__(self, provider: LLMProvider | None, mode: str, *, max_calls: int = 50,
                 rephrase: bool = True) -> None:
        self.provider = provider if mode != "off" else None
        self.mode = mode if provider is not None else "off"
        self.max_calls = max_calls
        self.rephrase_enabled = rephrase
        self.calls = 0
        self.last_error: str | None = None

    @property
    def active(self) -> bool:
        return self.provider is not None and self.calls < self.max_calls

    def classify(self, text: str, matcher: SupplierMatcher | None) -> tuple[ClassifiedIntent | None, str | None]:
        """(classification, rejection reason). ``None`` classification means: keep the rule-based result."""
        if not self.active:
            return None, None
        allowed = ", ".join(i.value for i in Intent)
        prompt, _ = redact(f"Allowed intents: {allowed}\nQuestion: {text}")
        self.calls += 1
        try:
            out = self.provider.complete_structured(prompt, LlmIntent, system=INTENT_SYSTEM_PROMPT,  # type: ignore[union-attr]
                                                    temperature=0.0, max_tokens=300)
        except (LLMError, ValidationError) as exc:
            self.last_error = type(exc).__name__
            return None, f"llm error: {type(exc).__name__}"
        msg = normalize(text)
        evidence = normalize(out.evidence)
        if len(evidence) < 3 or evidence not in msg:
            return None, "evidence not found in the message"
        if out.intent is Intent.UNKNOWN_INTENT:
            return None, "llm returned unknown_intent"
        refs = [r for r in (out.invoice_reference, out.supplier_reference) if r]
        for ref in refs:
            if normalize(ref) not in msg:
                return None, "reference not present in the message"
        entities = extract_entities(" ".join(refs), matcher) if refs else Entities()
        return ClassifiedIntent(intent=out.intent, confidence=0.5, method=ClassificationMethod.LLM,
                                matched_terms=[out.evidence[:40]], entities=entities), None

    def rephrase(self, text: str, lang: Language) -> tuple[str | None, str | None]:
        """(accepted rewording or None, rejection reason)."""
        if not (self.active and self.rephrase_enabled):
            return None, None
        payload, _ = redact(text)
        if payload != text:  # never send identifiers that the redactor had to hide
            return None, "answer contains data that may not leave the machine"
        self.calls += 1
        try:
            out = self.provider.complete_structured(  # type: ignore[union-attr]
                f"Language: {'German' if lang is Language.DE else 'English'}\nAnswer:\n{text}", LlmRephrase,
                system=REPHRASE_SYSTEM_PROMPT, temperature=0.0, max_tokens=900)
        except (LLMError, ValidationError) as exc:
            self.last_error = type(exc).__name__
            return None, f"llm error: {type(exc).__name__}"
        reason = verify_rephrase(text, out.text, lang)
        if reason:
            return None, reason
        return out.text.strip(), None
