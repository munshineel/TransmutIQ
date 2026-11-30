"""Groq provider (with a fake client) and the deterministic mock provider."""

from __future__ import annotations

import os
from types import SimpleNamespace

import httpx
import pytest
from pydantic import BaseModel, Field

import groq
from tests.conftest import FAKE_KEY, make_settings
from transmutiq.integrations.llm_provider import (
    GroqProvider,
    LLMConfigurationError,
    LLMError,
    LLMRateLimitError,
    LLMResponseValidationError,
    MockLLMProvider,
    get_llm_provider,
    synthesize_from_schema,
)


class ExtractedEvent(BaseModel):
    activity: str
    invoice_number: str | None = None
    confidence: float = Field(ge=0, le=1)
    language: str = Field(pattern="^(de|en)$", default="de")


# --- fake Groq client ----------------------------------------------------------
def _completion(content: str, model: str = "openai/gpt-oss-120b") -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
    )


def _status_error(cls: type, status: int, headers: dict[str, str] | None = None) -> Exception:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(status, request=request, headers=headers or {})
    return cls("error", response=response, body=None)


class FakeClient:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: object) -> object:
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _provider(outcomes: list[object], **settings: object) -> tuple[GroqProvider, FakeClient, list[float]]:
    sleeps: list[float] = []
    client = FakeClient(outcomes)
    cfg = make_settings(groq_api_key=FAKE_KEY, llm_max_retries=2, **settings)
    return GroqProvider(cfg, client=client, sleep=sleeps.append), client, sleeps


# --- Groq provider ----------------------------------------------------------------
def test_groq_requires_key() -> None:
    with pytest.raises(LLMConfigurationError):
        GroqProvider(make_settings())


def test_groq_complete_success() -> None:
    provider, client, _ = _provider([_completion("Hallo")])
    response = provider.complete("Sag Hallo", system="Du bist hilfreich.")
    assert response.content == "Hallo"
    assert response.provider == "groq"
    assert response.usage.total_tokens == 15
    sent = client.requests[0]
    assert sent["model"] == "openai/gpt-oss-120b"
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]


def test_groq_structured_output_validated() -> None:
    provider, client, _ = _provider(
        [_completion('{"activity": "Approve Invoice", "invoice_number": "RE-1", "confidence": 0.9, "language": "de"}')]
    )
    event = provider.complete_structured("Rechnung RE-1 wurde freigegeben.", ExtractedEvent)
    assert event.activity == "Approve Invoice"
    fmt = client.requests[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["name"] == "ExtractedEvent"


def test_groq_structured_output_repairs_once_then_fails() -> None:
    bad = _completion('{"activity": "x", "confidence": 7}')
    provider, client, _ = _provider([bad, _completion('{"activity": "x", "confidence": 0.5}')])
    assert provider.complete_structured("text", ExtractedEvent).confidence == 0.5
    assert len(client.requests) == 2

    provider, _, _ = _provider([bad, bad])
    with pytest.raises(LLMResponseValidationError):
        provider.complete_structured("text", ExtractedEvent)


def test_groq_rate_limit_retries_with_retry_after() -> None:
    err = _status_error(groq.RateLimitError, 429, {"retry-after": "3"})
    provider, client, sleeps = _provider([err, _completion("ok")])
    response = provider.complete("hi")
    assert response.content == "ok"
    assert response.attempts == 2
    assert sleeps == [3.0]


def test_groq_transient_errors_use_exponential_backoff() -> None:
    err = _status_error(groq.InternalServerError, 503)
    provider, _, sleeps = _provider([err, err, _completion("ok")], llm_retry_base_delay_seconds=1.0)
    assert provider.complete("hi").content == "ok"
    assert len(sleeps) == 2
    assert 1.0 <= sleeps[0] < 1.5 and 2.0 <= sleeps[1] < 2.5


def test_groq_persistent_rate_limit_falls_back_then_raises() -> None:
    err = _status_error(groq.RateLimitError, 429, {"retry-after": "0"})
    provider, client, _ = _provider([err] * 6)
    with pytest.raises(LLMRateLimitError):
        provider.complete("hi")
    models = [r["model"] for r in client.requests]
    assert models == ["openai/gpt-oss-120b"] * 3 + ["openai/gpt-oss-20b"] * 3


def test_groq_fatal_error_not_retried_and_key_not_leaked() -> None:
    err = _status_error(groq.AuthenticationError, 401)
    provider, client, sleeps = _provider([err])
    with pytest.raises(LLMError) as info:
        provider.complete("hi")
    assert len(client.requests) == 1 and sleeps == []
    assert FAKE_KEY not in str(info.value)


def test_groq_unknown_model_uses_fallback() -> None:
    err = _status_error(groq.NotFoundError, 404)
    provider, client, _ = _provider([err, _completion("ok", model="openai/gpt-oss-20b")])
    assert provider.complete("hi").model == "openai/gpt-oss-20b"
    assert [r["model"] for r in client.requests] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


# --- Mock provider ----------------------------------------------------------------
def test_mock_is_deterministic() -> None:
    a, b = MockLLMProvider(), MockLLMProvider()
    assert a.complete("Wo ist meine Rechnung?").content == b.complete("Wo ist meine Rechnung?").content
    assert a.complete("x").content != a.complete("y").content


def test_mock_structured_output_is_valid_and_deterministic() -> None:
    first = MockLLMProvider().complete_structured("Invoice approved", ExtractedEvent)
    second = MockLLMProvider().complete_structured("Invoice approved", ExtractedEvent)
    assert isinstance(first, ExtractedEvent)
    assert first == second
    assert 0 <= first.confidence <= 1


def test_mock_canned_responses() -> None:
    canned = ExtractedEvent(activity="Approve Invoice", confidence=1.0, language="en")
    provider = MockLLMProvider(canned={"approved": canned, "hello": "Hallo!"})
    assert provider.complete_structured("Invoice 4711 approved", ExtractedEvent) == canned
    assert provider.complete("say hello").content == "Hallo!"
    assert len(provider.calls) == 2


def test_synthesize_handles_nested_models() -> None:
    class Line(BaseModel):
        description: str
        quantity: int = Field(ge=1, le=10)

    class Doc(BaseModel):
        lines: list[Line]
        total: float = Field(gt=0)
        note: str | None

    doc = Doc.model_validate(synthesize_from_schema(Doc.model_json_schema(), "seed"))
    assert doc.lines and 1 <= doc.lines[0].quantity <= 10 and doc.total > 0


# --- Factory ----------------------------------------------------------------------
def test_factory_selects_mock_without_key() -> None:
    assert isinstance(get_llm_provider(make_settings()), MockLLMProvider)


def test_factory_selects_groq_with_key() -> None:
    assert isinstance(get_llm_provider(make_settings(groq_api_key=FAKE_KEY)), GroqProvider)


def test_factory_groq_mode_without_key_fails() -> None:
    with pytest.raises(LLMConfigurationError):
        get_llm_provider(make_settings(llm_mode="groq"))


# --- Live (opt-in) ----------------------------------------------------------------
@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM_TESTS") != "1",
    reason="set RUN_LIVE_LLM_TESTS=1 (and GROQ_API_KEY) to call the real Groq API",
)
def test_live_groq_structured_extraction() -> None:
    from transmutiq.config.settings import Settings

    settings = Settings()
    if not settings.has_groq_credentials:
        pytest.skip("GROQ_API_KEY not available")
    provider = GroqProvider(settings)
    event = provider.complete_structured(
        "E-Mail vom 12.01.2026: 'Die Rechnung RE-2026-0042 wurde heute von Frau Richter freigegeben.' "
        "Extract the AP process activity (English), the invoice number and the language of the text.",
        ExtractedEvent,
    )
    assert event.invoice_number and "0042" in event.invoice_number
    assert event.language == "de"
