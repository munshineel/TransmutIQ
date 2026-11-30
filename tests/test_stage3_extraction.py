"""Stage 3 extraction: event schema, strict Groq schema, rules (mock), Groq error handling, resolution."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from tests.conftest import FAKE_KEY, make_settings
from tests.stage3_support import EXTRACTED_AT, candidate, record, reference
from tests.test_llm_provider import FakeClient, _completion, _status_error
from transmutiq.discovery.extraction import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    LLMEventExtractor,
    RuleBasedExtractor,
    build_user_message,
    evidence_is_verbatim,
    extract_records,
    make_event_id,
    resolve_candidates,
    select_records,
)
from transmutiq.discovery.models import (
    CaseLinkMethod,
    CommunicationExtraction,
    EventCandidate,
    ExtractedEvent,
    ExtractionMethod,
    SourceType,
    TimestampQuality,
)
from transmutiq.discovery.rules import extract_with_rules, find_invoice_number, parse_text_date
from transmutiq.discovery.vocabulary import COMMUNICATION_ACTIVITIES, normalize_activity, same_business_event
from transmutiq.integrations.llm_provider import GroqProvider, MockLLMProvider, strict_json_schema

import groq

RULES = ExtractionMethod.DETERMINISTIC_RULES
GROQ = ExtractionMethod.GROQ_LLM


def resolve(rec, cands, method=RULES):  # type: ignore[no-untyped-def]
    return resolve_candidates(rec, cands, method=method, model=None, prompt_version="test", ref=reference(),
                              extracted_at=EXTRACTED_AT)


# --- schema --------------------------------------------------------------------------------
def test_candidate_requires_every_field() -> None:
    with pytest.raises(ValidationError):
        EventCandidate(activity="Supplier contacted", outcome="requested", confidence=0.9, evidence="x")  # type: ignore[call-arg]


def test_candidate_rejects_unknown_activity_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        candidate(activity="Invoice teleported")
    with pytest.raises(ValidationError):
        candidate(category="payment_status_request")


@pytest.mark.parametrize("bad", [{"confidence": 1.2}, {"confidence": -0.1}, {"evidence": ""},
                                 {"stated_date": "2024-13-01", "timestamp_basis": "stated_in_text"},
                                 {"stated_time": "25:00", "stated_date": "2024-03-01",
                                  "timestamp_basis": "stated_in_text"}])
def test_candidate_value_validation(bad: dict) -> None:
    with pytest.raises(ValidationError):
        candidate(**bad)


def test_timestamp_basis_consistency() -> None:
    with pytest.raises(ValidationError):
        candidate(timestamp_basis="stated_in_text")                       # stated basis without a date
    with pytest.raises(ValidationError):
        candidate(timestamp_basis="not_stated", stated_date="2024-03-01")  # a date without the stated basis
    assert candidate(timestamp_basis="stated_in_text", stated_date="2024-03-01").stated_date == "2024-03-01"


def test_extracted_event_never_carries_an_imprecise_timestamp() -> None:
    base = dict(event_id="X", case_id=None, invoice_id=None, supplier_id=None, activity="Supplier contacted",
                department_id=None, employee_id=None, employee_role=None, outcome="requested",
                exception_category=None, confidence=0.9, source_type=SourceType.EMAIL, source_record_id="EM-1",
                extraction_method=RULES, extraction_model=None, prompt_version=None,
                extraction_timestamp=EXTRACTED_AT, evidence="x", case_link_method=CaseLinkMethod.NONE)
    with pytest.raises(ValidationError):
        ExtractedEvent(**base, event_timestamp=datetime(2024, 1, 1), timestamp_quality=TimestampQuality.UNKNOWN)
    with pytest.raises(ValidationError):
        ExtractedEvent(**base, event_timestamp=None, timestamp_quality=TimestampQuality.SOURCE_RECORD)
    with pytest.raises(ValidationError):
        ExtractedEvent(**base, event_timestamp=None, timestamp_quality=TimestampQuality.UPPER_BOUND)
    ok = ExtractedEvent(**base, event_timestamp=None, timestamp_quality=TimestampQuality.UNKNOWN)
    assert ok.event_timestamp is None


def test_strict_schema_meets_groq_strict_mode_rules() -> None:
    schema = strict_json_schema(CommunicationExtraction)
    text = json.dumps(schema)
    for keyword in ('"default"', '"minimum"', '"maximum"', '"minLength"', '"format"', '"title"'):
        assert keyword not in text, keyword

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for key, value in node.items():
                if key in ("properties", "$defs"):
                    for sub in value.values():
                        walk(sub)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    # the closed list of communication activities survives as an enum (operational activities come from records)
    assert all(f'"{name}"' in text for name in COMMUNICATION_ACTIVITIES)


def test_prompt_never_shows_category_or_identifiers() -> None:
    rec = record(sender_name="Anna Schmidt", subject="Zahlung")
    message = build_user_message(rec)
    assert "INV-000001" not in message and "SUP-001" not in message and "EM-000001" not in message
    assert "category" not in message.lower()
    assert "never invent" in SYSTEM_PROMPT.lower() or "do not invent" in SYSTEM_PROMPT.lower()


# --- vocabulary ----------------------------------------------------------------------------
def test_activity_normalisation_and_equivalence() -> None:
    assert normalize_activity("Invoice received") == "Invoice received"
    assert normalize_activity("  invoice   RECEIVED ") == "Invoice received"
    assert normalize_activity("Invoice teleported") is None
    assert same_business_event("Goods receipt requested", "Internal clarification requested")
    assert not same_business_event("Invoice received", "Invoice posted")


def test_text_helpers() -> None:
    assert parse_text_date("fällig am 05.03.2024 und") == "2024-03-05"
    assert parse_text_date("due on 5 March 2024") == "2024-03-05"
    assert parse_text_date("am 31.02.2024") is None
    assert find_invoice_number("unsere Rechnung RE-2024-0001 vom") == "RE-2024-0001"


# --- deterministic rules (mock mode) -------------------------------------------------------
def test_rules_are_deterministic_and_labelled() -> None:
    rec = record("Sehr geehrte Damen und Herren, bitte teilen Sie uns mit, wann mit der Zahlung unserer "
                 "Rechnung RE-2024-0001 zu rechnen ist. Mit freundlichen Grüßen")
    first, second = extract_with_rules(rec), extract_with_rules(rec)
    assert first == second and [c.activity for c in first] == ["Payment status requested"]
    assert first[0].invoice_number == "RE-2024-0001" and first[0].timestamp_basis == "communication_time"
    attempt = RuleBasedExtractor().extract(rec)
    assert attempt.status == "extracted" and attempt.model is None
    assert RuleBasedExtractor.method is RULES


def test_rules_return_nothing_for_unrelated_text() -> None:
    assert RuleBasedExtractor().extract(record("Danke, schönes Wochenende!")).status == "no_events"


# --- resolution: case links, timestamps, evidence -----------------------------------------
def test_communication_time_uses_the_record_timestamp() -> None:
    (event,) = resolve(record(), [candidate()])
    assert event.timestamp_quality is TimestampQuality.SOURCE_RECORD
    assert event.event_timestamp == datetime(2024, 3, 5, 9, 30)
    assert event.case_id == "CASE-000001" and event.case_link_method is CaseLinkMethod.SOURCE_LINK
    assert event.employee_role == "Supplier"  # inbound supplier e-mail


def test_missing_record_time_is_never_invented() -> None:
    (event,) = resolve(record(ts=None), [candidate()])
    assert event.event_timestamp is None and event.timestamp_quality is TimestampQuality.UNKNOWN
    assert "source_timestamp_missing" in event.validation_messages


def test_not_stated_time_is_only_an_upper_bound() -> None:
    (event,) = resolve(record(), [candidate(timestamp_basis="not_stated")])
    assert event.event_timestamp is None
    assert event.timestamp_quality is TimestampQuality.UPPER_BOUND
    assert event.timestamp_upper_bound == datetime(2024, 3, 5, 9, 30)


def test_stated_dates_are_verified_against_the_text() -> None:
    rec = record("Die Rechnung war am 01.03.2024 fällig. Bitte um Zahlungsstatus")
    (ok,) = resolve(rec, [candidate(timestamp_basis="stated_in_text", stated_date="2024-03-01")])
    assert ok.timestamp_quality is TimestampQuality.EXPLICIT_DATE and ok.event_timestamp is None
    (invented,) = resolve(rec, [candidate(timestamp_basis="stated_in_text", stated_date="2024-02-14")])
    assert invented.timestamp_quality is TimestampQuality.UNKNOWN
    assert "stated_date_not_in_text" in invented.validation_messages and invented.confidence <= 0.5
    (timed,) = resolve(record("Am 01.03.2024 um 14:10 Uhr. Bitte um Zahlungsstatus"),
                       [candidate(timestamp_basis="stated_in_text", stated_date="2024-03-01", stated_time="14:10")])
    assert timed.timestamp_quality is TimestampQuality.EXPLICIT_DATETIME
    assert timed.event_timestamp == datetime(2024, 3, 1, 14, 10)


def test_future_stated_date_is_a_plan_not_an_event() -> None:
    rec = record("Zahlung erfolgt am 20.03.2024. Bitte um Zahlungsstatus")
    (event,) = resolve(rec, [candidate(timestamp_basis="stated_in_text", stated_date="2024-03-20")])
    assert event.timestamp_quality is TimestampQuality.UNKNOWN and event.event_timestamp is None
    assert "stated_date_after_communication" in event.validation_messages


def test_case_link_by_invoice_number_when_the_source_has_no_link() -> None:
    rec = record(invoice_id=None, supplier_id="SUP-002")
    (event,) = resolve(rec, [candidate(invoice_number="RE-2024-0002")])
    assert event.case_id == "CASE-000002" and event.case_link_method is CaseLinkMethod.TEXT_INVOICE_NUMBER
    (unknown,) = resolve(rec, [candidate(invoice_number="NOPE-1")])
    assert unknown.case_id is None and "invoice_reference_unknown_number" in unknown.validation_messages
    (ambiguous,) = resolve(rec, [candidate(invoice_number="DUP-1")])
    assert ambiguous.case_id is None and "invoice_reference_ambiguous_number" in ambiguous.validation_messages


def test_conflicting_invoice_reference_keeps_the_system_link_and_warns() -> None:
    (event,) = resolve(record(), [candidate(invoice_number="RE-2024-0004")])  # same supplier, other invoice
    assert event.case_id == "CASE-000001" and "invoice_reference_conflict" in event.validation_messages


def test_non_verbatim_evidence_caps_confidence() -> None:
    assert evidence_is_verbatim("Bitte  um\nZahlungsstatus", record())
    (event,) = resolve(record(), [candidate(evidence="Der Lieferant ist verärgert", confidence=0.95)])
    assert "evidence_not_verbatim" in event.validation_messages and event.confidence <= 0.5


def test_event_ids_are_stable_and_duplicates_within_a_record_collapse() -> None:
    rec, cand = record(), candidate()
    assert make_event_id(rec, cand, RULES) == make_event_id(rec, cand, RULES)
    assert make_event_id(rec, cand, RULES) != make_event_id(rec, cand, GROQ)
    assert len(resolve(rec, [cand, cand])) == 1


def test_select_records_is_deterministic_and_stratified() -> None:
    recs = [record(record_id=f"EM-{i:06d}", direction=("inbound", "outbound", "internal")[i % 3]) for i in range(30)]
    recs += [record(source_type=SourceType.SUPPORT_TICKET, record_id=f"TCK-{i:05d}", channel="portal")
             for i in range(10)]
    sample = select_records(recs, 8)
    assert sample == select_records(recs, 8) and len(sample) == 8
    assert {r.direction or r.channel for r in sample} == {"inbound", "outbound", "internal", "portal"}
    assert select_records(recs, None) == recs and select_records(recs, 0) == []


# --- Groq extractor (fake client, no network) ---------------------------------------------
def _payload(*events: dict) -> str:
    return json.dumps({"events": list(events)})


def _cand_dict(**overrides: object) -> dict:
    return candidate(**overrides).model_dump()


def _groq(outcomes: list[object], **kw: object) -> tuple[LLMEventExtractor, FakeClient, list[float]]:
    sleeps: list[float] = []
    client = FakeClient(outcomes)
    provider = GroqProvider(make_settings(groq_api_key=FAKE_KEY, llm_max_retries=2), client=client,
                            sleep=sleeps.append)
    return LLMEventExtractor(provider, sleep=sleeps.append, **kw), client, sleeps


def test_groq_extraction_uses_strict_schema_and_records_usage() -> None:
    extractor, client, _ = _groq([_completion(_payload(_cand_dict()))])
    attempt = extractor.extract(record())
    assert attempt.status == "extracted" and attempt.candidates[0].activity == "Payment status requested"
    assert attempt.prompt_tokens == 10 and attempt.completion_tokens == 5
    fmt = client.requests[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert client.requests[0]["temperature"] == 0.0
    assert all("JSON schema" not in m["content"] for m in client.requests[0]["messages"] if m["role"] == "system"
               and m["content"] != SYSTEM_PROMPT)


def test_groq_invalid_json_is_retried_once_then_marked_failed() -> None:
    extractor, client, _ = _groq([_completion("not json"), _completion(_payload(_cand_dict()))])
    assert extractor.extract(record()).status == "extracted" and len(client.requests) == 2
    extractor, client, _ = _groq([_completion("not json"), _completion('{"events": [{"activity": "x"}]}')])
    attempt = extractor.extract(record())
    assert attempt.status == "failed" and "LLMResponseValidationError" in (attempt.error or "")


def test_groq_rate_limit_backs_off_then_succeeds() -> None:
    err = _status_error(groq.RateLimitError, 429, {"retry-after": "3"})
    extractor, client, sleeps = _groq([err, _completion(_payload())])
    attempt = extractor.extract(record())
    assert attempt.status == "no_events" and 3.0 in sleeps and len(client.requests) == 2


def test_groq_persistent_rate_limit_fails_the_record_not_the_run() -> None:
    err = _status_error(groq.RateLimitError, 429, {"retry-after": "1"})
    extractor, _, _ = _groq([err] * 6)
    attempt = extractor.extract(record())
    assert attempt.status == "failed" and "LLMRateLimitError" in (attempt.error or "")


def test_circuit_breaker_skips_remaining_records_and_logs_them() -> None:
    bad = [_completion("x")] * 6
    extractor, _, _ = _groq(bad, max_consecutive_failures=3)
    recs = [record(record_id=f"EM-{i:06d}") for i in range(5)]
    out = extract_records(recs, extractor, reference(), extracted_at=EXTRACTED_AT)
    # every record gets a log row, none is silently dropped; skipped records are retried next run
    assert [log.status for log in out.logs] == ["failed", "failed", "failed", "skipped", "skipped"]
    assert out.circuit_open_reason and out.events == []


def test_pacing_waits_between_calls() -> None:
    clock = iter([0.0, 0.0, 0.5, 0.5, 5.0, 5.0])
    sleeps: list[float] = []
    provider = MockLLMProvider(make_settings())
    extractor = LLMEventExtractor(provider, min_interval_seconds=2.0, sleep=sleeps.append,
                                  clock=lambda: next(clock))
    extractor._pace()
    extractor._pace()
    assert sleeps and sleeps[0] == pytest.approx(2.0)


def test_schema_invalid_llm_output_is_recorded_as_failed() -> None:
    """The generic mock LLM fills strings with placeholders, which the event model rejects (stated_date is not
    a date). The record is marked failed with the reason; nothing is invented and the run continues."""
    extractor = LLMEventExtractor(MockLLMProvider(make_settings()))
    attempt = extractor.extract(record())
    assert attempt.status == "failed" and attempt.candidates == []
    assert "LLMResponseValidationError" in (attempt.error or "")


def test_cache_hit_skips_the_extractor() -> None:
    extractor, client, _ = _groq([_completion(_payload(_cand_dict()))])
    store: dict[str, object] = {}

    def put(rec, digest, method, model, prompt, attempt):  # type: ignore[no-untyped-def]
        store[digest] = attempt

    def get(rec, digest, method, model, prompt):  # type: ignore[no-untyped-def]
        return store.get(digest)

    first = extract_records([record()], extractor, reference(), extracted_at=EXTRACTED_AT, cache_get=get, cache_put=put)
    second = extract_records([record()], extractor, reference(), extracted_at=EXTRACTED_AT, cache_get=get, cache_put=put)
    assert len(client.requests) == 1
    assert second.logs[0].from_cache and not first.logs[0].from_cache
    assert [e.event_id for e in first.events] == [e.event_id for e in second.events]
    assert first.logs[0].prompt_version == PROMPT_VERSION
