"""Optional LLM assistance (Groq or the deterministic mock) for unstructured invoice text.

When it runs
    Only for documents processed from text (digital PDF or OCR) and only when deterministic
    extraction left eligible fields *missing* or *uncertain*. XML-sourced documents never go to
    the LLM. LLM assistance is **off by default** (``llm_mode="off"``).

What is sent
    The document's text lines (PDF text layer or OCR output), truncated to ``llm_max_chars``,
    after redaction: IBANs, VAT IDs, e-mail addresses and phone numbers are replaced by
    placeholders, so bank details and tax identifiers never leave the machine. File names,
    paths, hashes and other documents are never sent. IBAN and VAT ID fields are not eligible.

How suggestions are used
    The response is validated with Pydantic (structured output). Each suggestion must quote
    its evidence verbatim from the text that was sent, and the value must appear in that quote
    (grounding check); otherwise it is rejected. Accepted values only fill *missing* fields and
    are always marked ``uncertain`` with method ``llm`` (confidence <= 0.5). If a suggestion
    disagrees with a deterministic value, the deterministic value stays and the suggestion is
    kept as an alternative with an INFO discrepancy. The LLM never overrides XML values and
    never changes validation results.
"""

from __future__ import annotations

import re
import time
from typing import Literal

from pydantic import BaseModel, Field

from transmutiq.config.logging_config import get_logger
from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.extraction import (
    AMOUNT_PATTERN,
    DATE_PATTERN,
    IBAN_RE,
    VAT_ID_RE,
    TextLine,
    parse_amount,
    parse_date,
)
from transmutiq.document_intelligence.models import (
    Discrepancy,
    Evidence,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldCandidate,
    FieldStatus,
    LlmInfo,
    Severity,
)
from transmutiq.document_intelligence.reconciliation import values_equal
from transmutiq.integrations.llm_provider import LLMError, LLMProvider

logger = get_logger(__name__)

LLM_PRIOR_CONFIDENCE = 0.40

LlmFieldName = Literal[
    "supplier.name", "supplier.address", "customer.name", "customer.address", "invoice.invoice_number",
    "invoice.invoice_date", "invoice.due_date", "invoice.purchase_order_reference", "invoice.currency",
    "invoice.net_amount", "invoice.vat_amount", "invoice.gross_amount",
]
ELIGIBLE_FIELDS: tuple[str, ...] = LlmFieldName.__args__  # type: ignore[attr-defined]


class LlmFieldSuggestion(BaseModel):
    field: LlmFieldName
    value: str = Field(max_length=200, description="value exactly as printed in the text")
    evidence: str = Field(max_length=300, description="verbatim quote from the text that contains the value")


class LlmExtractionResponse(BaseModel):
    suggestions: list[LlmFieldSuggestion] = Field(default_factory=list, max_length=20)


SYSTEM_PROMPT = (
    "You extract fields from the text of a German or English supplier invoice. "
    "Only report a field when its value is literally present in the text. Never guess, compute or translate values. "
    "For each field return the value exactly as printed and a short verbatim quote (evidence) from the text that "
    "contains it. Omit fields you cannot find. Placeholders such as [IBAN] or [VAT-ID] are redacted data: ignore them."
)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"(?i)\b(Tel\.?|Telefon|Phone|Fax|Mobil|Mobile)\s*[:.]?\s*[+\d][\d\s/().-]{5,}\d")


def redact(text: str) -> tuple[str, int]:
    count = 0

    def sub(pattern: re.Pattern[str], repl: str, value: str) -> str:
        nonlocal count
        new, n = pattern.subn(repl, value)
        count += n
        return new

    text = sub(IBAN_RE, "[IBAN]", text)
    text = sub(VAT_ID_RE, "[VAT-ID]", text)
    text = sub(_EMAIL_RE, "[EMAIL]", text)
    text = sub(_PHONE_RE, r"\1 [PHONE]", text)
    return text, count


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _normalise(field: str, value: str, evidence: str) -> tuple[str | None, str | None]:
    """Canonical value if it is grounded in the evidence quote, else (None, reason)."""
    if field.endswith(("_amount",)):
        amount = parse_amount(value)
        if amount is None:
            return None, "value is not an amount"
        if not any(parse_amount(m.group(0)) == amount for m in re.finditer(AMOUNT_PATTERN, evidence)):
            return None, "amount not found in the evidence quote"
        return str(amount), None
    if field.endswith("_date"):
        iso, _ = parse_date(value)
        if iso is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
            iso = value.strip()
        if iso is None:
            return None, "value is not a date"
        if not any(parse_date(m.group(0))[0] == iso for m in re.finditer(DATE_PATTERN, evidence, re.IGNORECASE)):
            return None, "date not found in the evidence quote"
        return iso, None
    if field == "invoice.currency":
        code = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code) or code not in evidence.upper():
            return None, "currency code not found in the evidence quote"
        return code, None
    if _squash(value) not in _squash(evidence):
        return None, "value not found in the evidence quote"
    return " ".join(value.split()), None


class LlmAssistant:
    """Calls the provider for one document at a time, with pacing, a call cap and a circuit breaker."""

    def __init__(self, provider: LLMProvider, config: DocumentIntelligenceConfig) -> None:
        self.provider, self.cfg = provider, config
        self.mode = config.llm_mode
        self.calls = 0
        self.consecutive_errors = 0
        self._last_call = 0.0

    def _pace(self) -> None:
        wait = self.cfg.llm_min_interval_seconds - (time.monotonic() - self._last_call)
        if self._last_call and wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def fields_to_request(self, doc: ExtractedInvoiceDocument) -> list[str]:
        return [name for name in ELIGIBLE_FIELDS
                if doc.field(name).status in (FieldStatus.MISSING, FieldStatus.UNCERTAIN) or not doc.field(name).is_present]

    def assist(self, doc: ExtractedInvoiceDocument, lines: list[TextLine]) -> LlmInfo:
        info = LlmInfo(mode=self.mode, provider=self.provider.name, model=self.provider.model)
        if doc.metadata.extraction_method not in (ExtractionMethod.PDF_TEXT, ExtractionMethod.OCR):
            info.skipped_reason = "structured XML available; LLM not used"
            return info
        wanted = self.fields_to_request(doc)
        if not wanted:
            info.skipped_reason = "deterministic extraction found every eligible field"
            return info
        if not lines:
            info.skipped_reason = "no text available"
            return info
        if self.cfg.llm_max_documents is not None and self.calls >= self.cfg.llm_max_documents:
            info.skipped_reason = f"LLM call limit of {self.cfg.llm_max_documents} documents reached"
            return info
        if self.consecutive_errors >= self.cfg.llm_max_consecutive_errors:
            info.skipped_reason = "LLM disabled for this batch after repeated errors (circuit breaker)"
            return info
        text, redactions = redact("\n".join(line.text for line in lines))
        text = text[: self.cfg.llm_max_chars]
        info.fields_requested, info.characters_sent, info.redactions = wanted, len(text), redactions
        user = ("Fields to find: " + ", ".join(wanted) + "\n\nInvoice text:\n<<<\n" + text + "\n>>>")
        self._pace()
        self.calls += 1
        info.called = True
        try:
            response = self.provider.complete_structured(
                user, LlmExtractionResponse, system=SYSTEM_PROMPT, temperature=0.0,
                validation_retries=self.cfg.llm_validation_retries, strict=self.mode == "groq")
        except (LLMError, ValueError) as exc:
            self.consecutive_errors += 1
            info.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            logger.warning("LLM assistance failed for %s: %s", doc.metadata.document_id, info.error)
            return info
        except Exception as exc:  # network or SDK errors must not stop the batch
            self.consecutive_errors += 1
            info.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            return info
        self.consecutive_errors = 0
        last = self.provider.last_response
        if last is not None:
            info.prompt_tokens, info.completion_tokens = last.usage.prompt_tokens, last.usage.completion_tokens
            info.attempts = last.attempts
            info.model = last.model
        self._apply(doc, response, text, wanted, info)
        return info

    def _apply(self, doc: ExtractedInvoiceDocument, response: LlmExtractionResponse, sent_text: str,
               wanted: list[str], info: LlmInfo) -> None:
        sent = _squash(sent_text)
        for s in response.suggestions:
            label = f"{s.field}={s.value!r}"
            if s.field not in wanted:
                info.suggestions_rejected.append(f"{label}: field was not requested")
                continue
            if not s.evidence.strip() or _squash(s.evidence) not in sent:
                info.suggestions_rejected.append(f"{label}: evidence is not a verbatim quote of the text sent")
                continue
            value, reason = _normalise(s.field, s.value, s.evidence)
            if value is None:
                info.suggestions_rejected.append(f"{label}: {reason}")
                continue
            fv = doc.field(s.field)
            evidence = Evidence(source=ExtractionMethod.LLM, location="LLM suggestion (evidence quoted from text)",
                                snippet=s.evidence[:300])
            if not fv.is_present:
                fv.value = value
                fv.method, fv.status, fv.confidence = ExtractionMethod.LLM, FieldStatus.UNCERTAIN, LLM_PRIOR_CONFIDENCE
                fv.evidence = [evidence]
                fv.notes.append(f"suggested by {info.provider}/{info.model}; grounded in the text; needs confirmation")
                info.suggestions_accepted.append(label)
            elif values_equal(fv.value_type, fv.value, value):
                fv.notes.append("LLM suggestion agrees")
                info.suggestions_accepted.append(f"{label} (agrees)")
            else:
                fv.alternatives.append(FieldCandidate(value=value, method=ExtractionMethod.LLM,
                                                      confidence=LLM_PRIOR_CONFIDENCE, evidence=[evidence],
                                                      note="LLM suggestion; deterministic value kept"))
                doc.discrepancies.append(Discrepancy(
                    field=s.field, primary_method=fv.method, primary_value=fv.value, other_method=ExtractionMethod.LLM,
                    other_value=value, severity=Severity.INFO,
                    message=f"{s.field}: LLM suggests {value!r}, deterministic extraction found {fv.value!r}; kept the "
                            "deterministic value"))
                info.suggestions_rejected.append(f"{label}: disagrees with the deterministic value (kept)")
