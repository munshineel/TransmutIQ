"""Configuration and Groq credential handling."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.conftest import FAKE_KEY, make_settings
from transmutiq.config.settings import LLMMode


def test_defaults_without_key_use_mock() -> None:
    s = make_settings()
    assert s.llm_mode is LLMMode.AUTO
    assert not s.has_groq_credentials
    assert s.effective_llm_mode is LLMMode.MOCK


def test_key_enables_groq_in_auto_mode() -> None:
    s = make_settings(groq_api_key=FAKE_KEY)
    assert s.has_groq_credentials
    assert s.effective_llm_mode is LLMMode.GROQ


def test_blank_key_treated_as_missing() -> None:
    assert not make_settings(groq_api_key="   ").has_groq_credentials


def test_explicit_mock_mode_wins_over_key() -> None:
    s = make_settings(groq_api_key=FAKE_KEY, llm_mode="mock")
    assert s.effective_llm_mode is LLMMode.MOCK


def test_env_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setenv("LLM_MODE", "mock")
    s = make_settings()
    assert s.groq_model == "openai/gpt-oss-20b"
    assert s.llm_mode is LLMMode.MOCK


def test_secret_never_in_repr_or_summary() -> None:
    s = make_settings(groq_api_key=FAKE_KEY)
    assert FAKE_KEY not in repr(s)
    assert FAKE_KEY not in str(s.model_dump())
    summary = s.safe_summary()
    assert FAKE_KEY not in str(summary)
    assert summary["groq_api_key_configured"] is True


def test_invalid_values_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(log_level="LOUD")
    with pytest.raises(ValidationError):
        make_settings(llm_temperature=5)


def test_default_model_is_set() -> None:
    assert make_settings().groq_model == "openai/gpt-oss-120b"


def test_log_redaction(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from transmutiq.config.logging_config import RedactSecretsFilter

    record = logging.LogRecord("t", logging.INFO, __file__, 1, "key is %s", (FAKE_KEY,), None)
    RedactSecretsFilter().filter(record)
    assert FAKE_KEY not in record.getMessage()
    assert "REDACTED" in record.getMessage()
