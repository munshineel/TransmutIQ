"""Event extraction from e-mails and support tickets (Groq LLM or deterministic rules).

Flow per source record::

    SourceRecord --(Groq structured output | rules)--> EventCandidate[]
                 --resolve_candidates()------------> ExtractedEvent[]   (case, time, people, provenance)

The extractor only sees the record's text, direction and timestamps. Case,
invoice and supplier identifiers, employees and the event time are resolved
deterministically afterwards from operational records, so an LLM cannot invent
them. Failures never drop a record: every examined record gets a
:class:`RecordExtractionLog` entry, and failed records are retried on the next run.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, time as dtime
from typing import Any

from transmutiq.config.logging_config import get_logger
from transmutiq.discovery.models import (
    CaseLinkMethod,
    CommunicationExtraction,
    EventCandidate,
    ExtractedEvent,
    ExtractionMethod,
    RecordExtractionLog,
    SourceRecord,
    SourceType,
    TimestampQuality,
)
from transmutiq.discovery.rules import RULES_VERSION, extract_with_rules
from transmutiq.discovery.sources import ReferenceData, content_hash
from transmutiq.discovery.vocabulary import COMMUNICATION_ACTIVITIES, EXCEPTION_CATEGORIES, SUPPLIER_ROLE
from transmutiq.integrations.llm_provider import (
    LLMConfigurationError,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    LLMResponseValidationError,
)

logger = get_logger(__name__)

PROMPT_VERSION = "stage3-extraction-v1"

SYSTEM_PROMPT = f"""You extract accounts-payable process events from one business communication
(an e-mail or a support ticket) of NordWerk GmbH, a German manufacturer. Texts are German or English.

Return only events that the text itself supports. Rules:
1. activity must be one of: {", ".join(COMMUNICATION_ACTIVITIES)}.
2. The communication itself is usually one event, with timestamp_basis "communication_time":
   a supplier submitting an invoice -> "Invoice received"; NordWerk AP asking a supplier about a problem ->
   "Supplier contacted"; a supplier answering such a question -> "Clarification received"; an internal request to
   confirm a goods receipt -> "Goods receipt requested"; its confirmation -> "Goods receipt confirmed"; an approval
   reminder -> "Approval reminder sent"; forwarding an overdue approval to someone else -> "Approval escalated";
   a supplier asking when an invoice will be paid -> "Payment status requested"; AP answering -> "Payment status
   provided"; a supplier reminding of an overdue invoice -> "Payment reminder received"; a ticket reporting a stuck
   approval -> "Approval delay reported"; a ticket reporting a returned payment -> "Payment failure reported"; an
   e-invoice that cannot be imported -> "E-invoice import error reported"; AP telling a supplier that an invoice
   was submitted twice -> "Duplicate invoice notified"; a supplier announcing new address or bank details ->
   "Supplier master data change requested"; any other supplier question -> "Supplier query received".
3. For a support ticket, the documented resolution may be a second event with timestamp_basis
   "resolution_recorded" (e.g. "Goods receipt confirmed", "Approval escalated", "E-invoice import resolved",
   "Payment status provided", "Supplier master data updated").
4. An earlier event that the text reports may be added: use "stated_in_text" with stated_date (YYYY-MM-DD) only
   if the text states the date of that event (e.g. "wartet seit dem 07.03.2025" = approval requested on
   2025-03-07); otherwise use "not_stated" (e.g. "Die Zahlung wurde von der Bank zurückgegeben" -> "Payment
   failed", not_stated). stated_time only if a time of day is written.
5. Never create events from invoice dates ("Rechnung vom ...", "invoice dated ..."), due dates or planned/future
   dates ("Zahlung für den ... vorgesehen", "payment planned for ..."). Never guess a date.
6. invoice_number / purchase_order_number: copy exactly as written, or null. Do not invent identifiers.
7. exception_category: one of {", ".join(EXCEPTION_CATEGORIES)}, or null if the text states no problem.
8. evidence: a short, contiguous verbatim quote (in the original language) copied exactly from the text, without
   ellipses or paraphrase, that supports the event.
9. confidence: 0.9-1.0 when the text states the event explicitly, 0.5-0.8 when it is implied, lower if unsure.
10. If the communication contains no accounts-payable process event (e.g. an access request), return no events."""


def build_user_message(record: SourceRecord) -> str:
    """The record as the extractor sees it: text, direction, timestamps. No operational category, no ids."""
    payload: dict[str, Any] = {
        "source_type": record.source_type.value,
        "communication_timestamp": record.record_timestamp.isoformat(sep=" ") if record.record_timestamp else None,
    }
    if record.source_type is SourceType.EMAIL:
        payload |= {"direction": record.direction, "from": record.sender_name, "to": record.recipient_name,
                    "subject": record.subject, "body": record.body}
    else:
        payload |= {"channel": record.channel, "requester": record.sender_name, "status": record.status,
                    "ticket_closed_timestamp": record.closed_at.isoformat(sep=" ") if record.closed_at else None,
                    "subject": record.subject, "description": record.body, "resolution": record.resolution}
    return json.dumps(payload, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------------------
# Extractors
# ---------------------------------------------------------------------------
@dataclass
class ExtractionAttempt:
    candidates: list[EventCandidate]
    status: str                       # extracted | no_events | failed | skipped
    attempts: int = 1
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    error: str | None = None
    model: str | None = None
    raw: str | None = None            # JSON of the validated candidates (cache payload)


class RuleBasedExtractor:
    """Deterministic offline extractor (mock mode). Same input -> same output, no network."""

    method = ExtractionMethod.DETERMINISTIC_RULES
    model = None
    prompt_version = RULES_VERSION

    def extract(self, record: SourceRecord) -> ExtractionAttempt:
        candidates = extract_with_rules(record)
        return ExtractionAttempt(candidates=candidates, status="extracted" if candidates else "no_events")


class LLMEventExtractor:
    """Groq-backed extractor with pacing, bounded retries and a circuit breaker.

    * Transport retries, rate-limit back-off (``retry-after``), timeouts and the fallback
      model are handled by :class:`~transmutiq.integrations.llm_provider.GroqProvider`
      (``LLM_MAX_RETRIES``, ``LLM_TIMEOUT_SECONDS``).
    * Invalid structured output is sent back once with the validation error
      (``complete_structured(validation_retries=1)``), then the record is marked failed.
    * After ``max_consecutive_failures`` failures in a row (or a configuration error) the
      remaining records are skipped, not silently dropped: they are logged as ``skipped``
      and retried on the next run.
    """

    method = ExtractionMethod.GROQ_LLM
    prompt_version = PROMPT_VERSION

    def __init__(self, provider: LLMProvider, *, min_interval_seconds: float = 0.0,
                 max_consecutive_failures: int = 5, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.provider = provider
        self.min_interval_seconds = min_interval_seconds
        self.max_consecutive_failures = max_consecutive_failures
        self._sleep, self._clock = sleep, clock
        self._last_call: float | None = None
        self._consecutive_failures = 0
        self.circuit_open_reason: str | None = None

    @property
    def model(self) -> str:
        return self.provider.model

    def _pace(self) -> None:
        if self._last_call is not None and self.min_interval_seconds > 0:
            wait = self.min_interval_seconds - (self._clock() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        self._last_call = self._clock()

    def extract(self, record: SourceRecord) -> ExtractionAttempt:
        if self.circuit_open_reason:
            return ExtractionAttempt([], "skipped", attempts=0, error=self.circuit_open_reason, model=self.model)
        self._pace()
        started = time.perf_counter()
        self.provider.last_response = None
        try:
            result = self.provider.complete_structured(
                build_user_message(record), CommunicationExtraction, system=SYSTEM_PROMPT, temperature=0.0,
                validation_retries=1, strict=True)
        except (LLMConfigurationError, LLMRateLimitError, LLMResponseValidationError, LLMError) as exc:
            self._consecutive_failures += 1
            kind = type(exc).__name__
            if isinstance(exc, LLMConfigurationError) or self._consecutive_failures >= self.max_consecutive_failures:
                self.circuit_open_reason = (f"LLM extraction stopped after {self._consecutive_failures} consecutive "
                                            f"failure(s); last error {kind}")
                logger.error("%s", self.circuit_open_reason)
            logger.warning("extraction failed for %s %s: %s", record.source_type.value, record.source_record_id, kind)
            response = self.provider.last_response
            return ExtractionAttempt(
                [], "failed", attempts=getattr(response, "attempts", 1) or 1, error=f"{kind}: {str(exc)[:300]}",
                latency_ms=(time.perf_counter() - started) * 1000, model=self.model)
        self._consecutive_failures = 0
        response = self.provider.last_response
        usage = getattr(response, "usage", None)
        return ExtractionAttempt(
            candidates=list(result.events), status="extracted" if result.events else "no_events",
            attempts=getattr(response, "attempts", 1) or 1,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            latency_ms=(time.perf_counter() - started) * 1000,
            model=getattr(response, "model", None) or self.model,
            raw=result.model_dump_json())


# ---------------------------------------------------------------------------
# Resolution of candidates against operational records
# ---------------------------------------------------------------------------
_WS = re.compile(r"\s+")


def _squash(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()


def evidence_is_verbatim(evidence: str, record: SourceRecord) -> bool:
    """True if the quote occurs in the record text (whitespace- and case-insensitive)."""
    quote = _squash(evidence).strip(" .\"'„“”")
    return bool(quote) and quote in _squash(record.text)


def _date_written_in_text(iso_date: str, text: str) -> bool:
    d = datetime.fromisoformat(iso_date)
    forms = {d.strftime("%d.%m.%Y"), d.strftime("%Y-%m-%d"), f"{d.day} {d.strftime('%b')} {d.year}",
             f"{d.day:02d} {d.strftime('%b')} {d.year}", f"{d.day}.{d.month}.{d.year}"}
    lowered = text.lower()
    return any(f.lower() in lowered for f in forms)


def make_event_id(record: SourceRecord, candidate: EventCandidate, method: ExtractionMethod) -> str:
    key = "|".join([record.source_type.value, record.source_record_id, method.value, candidate.activity,
                    candidate.timestamp_basis, candidate.stated_date or "", candidate.stated_time or ""])
    return "XEV-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16].upper()


def resolve_candidates(record: SourceRecord, candidates: Iterable[EventCandidate], *, method: ExtractionMethod,
                       model: str | None, prompt_version: str | None, ref: ReferenceData,
                       extracted_at: datetime) -> list[ExtractedEvent]:
    """Turn extractor candidates into provenance-carrying events. Never invents a time or an identifier."""
    events: list[ExtractedEvent] = []
    seen_ids: set[str] = set()
    for cand in candidates:
        messages: list[str] = []
        confidence = cand.confidence

        # --- case link: the communication system's own link first, then the quoted invoice number
        supplier_id = record.related_supplier_id
        invoice_id, link = record.related_invoice_id, CaseLinkMethod.SOURCE_LINK
        text_invoice, reason = ref.resolve_invoice_number(cand.invoice_number, supplier_id)
        if invoice_id is None:
            if text_invoice is not None:
                invoice_id, link = text_invoice, CaseLinkMethod.TEXT_INVOICE_NUMBER
            else:
                link = CaseLinkMethod.NONE
                if cand.invoice_number:
                    messages.append(f"invoice_reference_{reason}")
        elif text_invoice is not None and text_invoice != invoice_id:
            messages.append("invoice_reference_conflict")
        if invoice_id is not None and supplier_id is None:
            supplier_id = ref.invoice_supplier.get(invoice_id)
        case_id = ref.invoice_case.get(invoice_id) if invoice_id else None
        if invoice_id is not None and case_id is None:
            messages.append("invoice_without_case")
            link = CaseLinkMethod.NONE

        # --- event time
        event_ts: datetime | None = None
        event_date = None
        upper: datetime | None = None
        if cand.timestamp_basis == "communication_time":
            if record.record_timestamp is not None:
                event_ts, quality = record.record_timestamp, TimestampQuality.SOURCE_RECORD
            else:
                quality = TimestampQuality.UNKNOWN
                messages.append("source_timestamp_missing")
        elif cand.timestamp_basis == "resolution_recorded":
            if record.closed_at is not None:
                upper, quality = record.closed_at, TimestampQuality.UPPER_BOUND
            else:
                quality = TimestampQuality.UNKNOWN
                messages.append("resolution_without_closure_time")
        elif cand.timestamp_basis == "stated_in_text":
            assert cand.stated_date is not None  # guaranteed by EventCandidate
            if not _date_written_in_text(cand.stated_date, record.text):
                quality = TimestampQuality.UNKNOWN
                messages.append("stated_date_not_in_text")
                confidence = min(confidence, 0.5)
            else:
                stated = datetime.fromisoformat(cand.stated_date)
                if cand.stated_time:
                    hh, mm = (int(x) for x in cand.stated_time.split(":"))
                    event_ts, quality = datetime.combine(stated.date(), dtime(hh, mm)), TimestampQuality.EXPLICIT_DATETIME
                else:
                    event_date, quality = stated.date(), TimestampQuality.EXPLICIT_DATE
                reference_time = record.record_timestamp
                if reference_time is not None and stated.date() > reference_time.date():
                    # a date after the message is a plan, not an observed event
                    messages.append("stated_date_after_communication")
                    event_ts, event_date, quality = None, None, TimestampQuality.UNKNOWN
                    confidence = min(confidence, 0.3)
        else:  # not_stated
            quality = TimestampQuality.UPPER_BOUND if record.record_timestamp else TimestampQuality.UNKNOWN
            upper = record.record_timestamp

        # --- people and department
        employee_id: str | None = None
        role: str | None = None
        is_supplier_side = (record.source_type is SourceType.EMAIL and record.direction == "inbound"
                            and cand.timestamp_basis == "communication_time")
        if is_supplier_side:
            role = SUPPLIER_ROLE
        elif cand.timestamp_basis == "resolution_recorded":
            employee_id = record.assigned_employee_id
        elif cand.timestamp_basis == "communication_time":
            employee_id = ref.employee_by_name(record.sender_name)
        if employee_id:
            role = ref.employee_role.get(employee_id)
        department_id = record.department_id or (ref.employee_department.get(employee_id) if employee_id else None)

        # --- evidence check (hallucination guard)
        if not evidence_is_verbatim(cand.evidence, record):
            messages.append("evidence_not_verbatim")
            confidence = min(confidence, 0.5)

        event_id = make_event_id(record, cand, method)
        if event_id in seen_ids:  # the same extractor returned the same event twice for one record
            continue
        seen_ids.add(event_id)
        events.append(ExtractedEvent(
            event_id=event_id, case_id=case_id, invoice_id=invoice_id if case_id else None,
            supplier_id=supplier_id, activity=cand.activity, event_timestamp=event_ts, event_date=event_date,
            timestamp_quality=quality, timestamp_upper_bound=upper, department_id=department_id,
            employee_id=employee_id, employee_role=role, outcome=cand.outcome,
            exception_category=cand.exception_category, confidence=round(confidence, 4),
            source_type=record.source_type, source_record_id=record.source_record_id, extraction_method=method,
            extraction_model=model, prompt_version=prompt_version, extraction_timestamp=extracted_at,
            evidence=cand.evidence, case_link_method=link if case_id else CaseLinkMethod.NONE,
            invoice_number_mentioned=cand.invoice_number, validation_messages=messages))
    return events


# ---------------------------------------------------------------------------
# Orchestration with a cache (implemented by the pipeline in DuckDB)
# ---------------------------------------------------------------------------
CacheGet = Callable[[SourceRecord, str, str, str | None, str], "ExtractionAttempt | None"]
CachePut = Callable[[SourceRecord, str, str, str | None, str, ExtractionAttempt], None]


@dataclass
class ExtractionOutput:
    events: list[ExtractedEvent] = field(default_factory=list)
    logs: list[RecordExtractionLog] = field(default_factory=list)
    circuit_open_reason: str | None = None


def extract_records(records: list[SourceRecord], extractor: RuleBasedExtractor | LLMEventExtractor,
                    ref: ReferenceData, *, extracted_at: datetime, cache_get: CacheGet | None = None,
                    cache_put: CachePut | None = None, progress_every: int = 50) -> ExtractionOutput:
    out = ExtractionOutput()
    method = extractor.method
    for i, record in enumerate(records, start=1):
        digest = content_hash(record)
        model = extractor.model
        attempt = cache_get(record, digest, method.value, model, extractor.prompt_version) if cache_get else None
        from_cache = attempt is not None
        if attempt is None:
            attempt = extractor.extract(record)
            if cache_put and attempt.status in ("extracted", "no_events") and method is ExtractionMethod.GROQ_LLM:
                cache_put(record, digest, method.value, model, extractor.prompt_version, attempt)
        events = resolve_candidates(record, attempt.candidates, method=method, model=attempt.model or model,
                                    prompt_version=extractor.prompt_version, ref=ref, extracted_at=extracted_at)
        out.events.extend(events)
        out.logs.append(RecordExtractionLog(
            source_type=record.source_type, source_record_id=record.source_record_id, content_sha256=digest,
            extraction_method=method, extraction_model=attempt.model or model,
            prompt_version=extractor.prompt_version, status=attempt.status,  # type: ignore[arg-type]
            candidate_count=len(attempt.candidates), event_count=len(events), attempts=attempt.attempts,
            prompt_tokens=attempt.prompt_tokens, completion_tokens=attempt.completion_tokens,
            latency_ms=round(attempt.latency_ms, 1), from_cache=from_cache, error=attempt.error,
            extracted_at=extracted_at))
        if progress_every and i % progress_every == 0:
            logger.info("extraction: %d/%d records (%s)", i, len(records), method.value)
    out.circuit_open_reason = getattr(extractor, "circuit_open_reason", None)
    return out


def select_records(records: list[SourceRecord], limit: int | None) -> list[SourceRecord]:
    """Deterministic stratified sample: round-robin over (source type, e-mail direction / ticket channel).

    With ``limit=None`` every record is returned. The strata use only structural fields, never content
    categories, so the sample is not tuned to the extraction rules.
    """
    if limit is None or limit >= len(records):
        return list(records)
    if limit <= 0:
        return []
    strata: dict[tuple[str, str], list[SourceRecord]] = {}
    for rec in records:
        key = (rec.source_type.value, rec.direction or rec.channel or "")
        strata.setdefault(key, []).append(rec)
    keys = sorted(strata)
    quota = dict.fromkeys(keys, 0)
    while sum(quota.values()) < limit:  # round-robin allocation, capped by stratum size
        for k in keys:
            if sum(quota.values()) < limit and quota[k] < len(strata[k]):
                quota[k] += 1
    picked: list[SourceRecord] = []
    for k in keys:
        queue, n = strata[k], quota[k]
        picked += [queue[(i * len(queue)) // n] for i in range(n)]  # evenly spaced, deterministic
    return sorted(picked, key=lambda r: (r.source_type.value, r.source_record_id))
