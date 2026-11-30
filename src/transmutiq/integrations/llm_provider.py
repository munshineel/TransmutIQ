"""LLM provider abstraction with a Groq implementation and a deterministic mock.

Design rules (see DECISIONS.md):

* Every LLM call goes through :class:`LLMProvider`, so the rest of the code never
  imports the Groq SDK directly and the whole platform can run offline in mock mode.
* Structured output is always validated with Pydantic. An LLM response that does
  not validate is an error, never silently accepted.
* The LLM is an assistant, not a decision maker: callers must never let LLM output
  override deterministic financial controls (enforced in the Stage 6 agent).
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError

from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import LLMMode, Settings, get_settings

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

Role = Literal["system", "user", "assistant"]


# ---------------------------------------------------------------------------
# Data structures and errors
# ---------------------------------------------------------------------------
class ChatMessage(BaseModel):
    role: Role
    content: str


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMResponse(BaseModel):
    content: str
    provider: str
    model: str
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: float = 0.0
    attempts: int = 1


class LLMError(RuntimeError):
    """Base class for provider errors. Messages never contain credentials."""


class LLMConfigurationError(LLMError):
    """Provider cannot be used with the current configuration (e.g. missing key)."""


class LLMRateLimitError(LLMError):
    """Rate limit still exceeded after all retries."""


class LLMResponseValidationError(LLMError):
    """The model returned output that does not match the requested schema."""


MessagesInput = str | Sequence[ChatMessage | dict[str, str]]


def _normalize_messages(messages: MessagesInput, system: str | None = None) -> list[ChatMessage]:
    if isinstance(messages, str):
        normalized = [ChatMessage(role="user", content=messages)]
    else:
        normalized = [m if isinstance(m, ChatMessage) else ChatMessage(**m) for m in messages]
    if system:
        normalized.insert(0, ChatMessage(role="system", content=system))
    if not normalized:
        raise ValueError("at least one message is required")
    return normalized


def _schema_instruction(schema: type[BaseModel]) -> str:
    return (
        "Respond with a single JSON object only, no prose, that validates against this JSON Schema:\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    )


_STRICT_UNSUPPORTED_KEYWORDS = frozenset({
    "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
    "pattern", "format", "minItems", "maxItems", "title", "examples",
})


def strict_json_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema for Groq strict structured outputs (constrained decoding).

    Groq strict mode requires every property to be listed in ``required`` and
    ``additionalProperties: false`` on every object; optional values are expressed
    as nullable types. Validation keywords whose support is not documented for
    strict mode (ranges, lengths, patterns, formats) are removed here; they stay in
    the Pydantic model, which remains the authoritative check after decoding.
    """

    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            out = {}
            for key, value in node.items():
                if key in ("properties", "$defs") and isinstance(value, dict):
                    out[key] = {name: clean(sub) for name, sub in value.items()}  # names are not keywords
                elif key not in _STRICT_UNSUPPORTED_KEYWORDS:
                    out[key] = clean(value)
            if out.get("type") == "object" or "properties" in out:
                out["additionalProperties"] = False
                out["required"] = list(out.get("properties", {}))
            return out
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    return clean(schema.model_json_schema())


def _extract_json(text: str) -> Any:
    """Parse JSON, tolerating code fences or surrounding prose."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


# ---------------------------------------------------------------------------
# Provider interface
# ---------------------------------------------------------------------------
class LLMProvider(ABC):
    """Common interface implemented by all LLM providers."""

    name: str = "base"
    #: Raw response of the most recent structured call (for provenance and cost reporting).
    last_response: LLMResponse | None = None

    @property
    @abstractmethod
    def model(self) -> str: ...

    @abstractmethod
    def _complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None,
        max_tokens: int | None,
        response_schema: type[BaseModel] | None,
    ) -> LLMResponse: ...

    def complete(
        self,
        messages: MessagesInput,
        *,
        system: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Free-text completion."""
        return self._complete(
            _normalize_messages(messages, system),
            temperature=temperature,
            max_tokens=max_tokens,
            response_schema=None,
        )

    def complete_structured(
        self,
        messages: MessagesInput,
        schema: type[T],
        *,
        system: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        validation_retries: int = 1,
        strict: bool = False,
    ) -> T:
        """Completion parsed and validated into ``schema``.

        If validation fails the model is asked once more (with the validation error)
        before :class:`LLMResponseValidationError` is raised. ``strict=True`` asks
        providers that support it for constrained decoding (see :func:`strict_json_schema`);
        the result is validated with Pydantic either way. The raw response of the last
        call (model, token usage, attempts) is kept in :attr:`last_response`.
        """
        msgs = _normalize_messages(messages, system)
        if not strict:
            # strict mode sends the schema as response_format and decoding is constrained to it,
            # so repeating it in the prompt would only cost tokens (and rate-limit budget)
            msgs.insert(0, ChatMessage(role="system", content=_schema_instruction(schema)))
        last_error: Exception | None = None
        for attempt in range(validation_retries + 1):
            response = self._complete(
                msgs, temperature=temperature, max_tokens=max_tokens, response_schema=schema,
                **({"strict": True} if strict else {}),
            )
            self.last_response = response
            try:
                return schema.model_validate(_extract_json(response.content))
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                logger.warning(
                    "Structured output failed validation (attempt %d/%d) for %s",
                    attempt + 1,
                    validation_retries + 1,
                    schema.__name__,
                )
                msgs = [
                    *msgs,
                    ChatMessage(role="assistant", content=response.content),
                    ChatMessage(
                        role="user",
                        content=f"That output was invalid: {str(exc)[:500]}. Return corrected JSON only.",
                    ),
                ]
        raise LLMResponseValidationError(
            f"{self.name} output did not validate against {schema.__name__}: {last_error}"
        )


# ---------------------------------------------------------------------------
# Groq provider
# ---------------------------------------------------------------------------
class GroqProvider(LLMProvider):
    """Groq chat-completions provider with retry, backoff and rate-limit handling."""

    name = "groq"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        if client is None:
            if not self.settings.has_groq_credentials:
                raise LLMConfigurationError(
                    "GROQ_API_KEY is not configured. Set it as an environment variable or in .env, "
                    "or use LLM_MODE=mock."
                )
            from groq import Groq  # imported lazily so mock mode needs no network stack

            client = Groq(
                api_key=self.settings.groq_api_key.get_secret_value(),  # type: ignore[union-attr]
                timeout=self.settings.llm_timeout_seconds,
                max_retries=0,  # retries are handled here so behaviour is explicit and testable
            )
        self._client = client
        self._sleep = sleep
        self._model = self.settings.groq_model

    @property
    def model(self) -> str:
        return self._model

    # -- error classification -------------------------------------------------
    @staticmethod
    def _error_kind(exc: Exception) -> str:
        """Classify an exception as 'rate_limit', 'transient' or 'fatal'."""
        try:
            import groq
        except ImportError:  # pragma: no cover - groq is a hard dependency
            groq = None  # type: ignore[assignment]
        if groq is not None:
            if isinstance(exc, groq.RateLimitError):
                return "rate_limit"
            if isinstance(exc, (groq.APITimeoutError, groq.APIConnectionError, groq.InternalServerError)):
                return "transient"
            if isinstance(exc, groq.APIStatusError):
                return "transient" if exc.status_code in {408, 409, 425, 500, 502, 503, 504} else "fatal"
        status = getattr(exc, "status_code", None)
        if status == 429:
            return "rate_limit"
        if status in {408, 500, 502, 503, 504} or isinstance(exc, (TimeoutError, ConnectionError)):
            return "transient"
        return "fatal"

    @staticmethod
    def _retry_after_seconds(exc: Exception) -> float | None:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None) or {}
        value = headers.get("retry-after") if hasattr(headers, "get") else None
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _backoff(self, attempt: int, exc: Exception) -> float:
        retry_after = self._retry_after_seconds(exc)
        if retry_after is not None:
            return min(retry_after, 60.0)
        base = self.settings.llm_retry_base_delay_seconds
        return min(base * (2**attempt) + random.uniform(0, base / 2 if base else 0), 30.0)

    # -- completion -----------------------------------------------------------
    def _request(self, model: str, messages: list[ChatMessage], **kwargs: Any) -> Any:
        return self._client.chat.completions.create(
            model=model, messages=[m.model_dump() for m in messages], **kwargs
        )

    def _complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None,
        max_tokens: int | None,
        response_schema: type[BaseModel] | None,
        strict: bool = False,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "temperature": self.settings.llm_temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.settings.llm_max_tokens,
        }
        if response_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": response_schema.__name__,
                    # strict=True: constrained decoding (supported by the gpt-oss models on Groq).
                    # Either way Pydantic validation is the authoritative check.
                    "schema": strict_json_schema(response_schema) if strict else response_schema.model_json_schema(),
                    "strict": strict,
                },
            }

        models = [self._model]
        if self.settings.groq_fallback_model and self.settings.groq_fallback_model != self._model:
            models.append(self.settings.groq_fallback_model)

        max_retries = self.settings.llm_max_retries
        attempts = 0
        last_exc: Exception | None = None
        for model in models:
            for attempt in range(max_retries + 1):
                attempts += 1
                started = time.perf_counter()
                try:
                    raw = self._request(model, messages, **kwargs)
                except Exception as exc:  # noqa: BLE001 - classified below
                    last_exc = exc
                    kind = self._error_kind(exc)
                    if kind == "fatal":
                        # 404 / model_decommissioned -> try the fallback model; others are final.
                        if getattr(exc, "status_code", None) == 404 and model != models[-1]:
                            logger.warning("Model %s unavailable, switching to fallback", model)
                            break
                        raise LLMError(f"Groq request failed ({type(exc).__name__}): {exc}") from None
                    if attempt >= max_retries:
                        break
                    delay = self._backoff(attempt, exc)
                    logger.warning(
                        "Groq %s error on %s (attempt %d/%d); retrying in %.1fs",
                        kind, model, attempt + 1, max_retries + 1, delay,
                    )
                    self._sleep(delay)
                    continue

                usage = getattr(raw, "usage", None)
                return LLMResponse(
                    content=raw.choices[0].message.content or "",
                    provider=self.name,
                    model=getattr(raw, "model", model) or model,
                    usage=TokenUsage(
                        prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                        completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                        total_tokens=getattr(usage, "total_tokens", 0) or 0,
                    ),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    attempts=attempts,
                )
            # Retries exhausted (or model unavailable): fall through to the next model.
            # Fallback models have separate rate limits on Groq, so this also helps on 429s.

        if last_exc is not None and self._error_kind(last_exc) == "rate_limit":
            raise LLMRateLimitError(f"Groq rate limit persisted after {attempts} attempts") from None
        raise LLMError(f"Groq request failed after {attempts} attempts: {last_exc}") from None


# ---------------------------------------------------------------------------
# Deterministic mock provider
# ---------------------------------------------------------------------------
class MockLLMProvider(LLMProvider):
    """Offline, deterministic provider for tests and key-less environments.

    * Same input -> same output, always (hash based, no randomness, no network).
    * ``canned`` maps a substring of the last user message to a fixed response
      (a string, a dict for structured calls, or a Pydantic model instance).
    * For structured calls without a canned match it builds a schema-valid object
      deterministically from the JSON Schema of the requested model.
    """

    name = "mock"

    def __init__(self, canned: dict[str, str | dict[str, Any] | BaseModel] | None = None) -> None:
        self.canned = dict(canned or {})
        self.calls: list[list[ChatMessage]] = []

    @property
    def model(self) -> str:
        return "mock-deterministic-v1"

    @staticmethod
    def _digest(messages: list[ChatMessage]) -> str:
        payload = json.dumps([m.model_dump() for m in messages], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _find_canned(self, messages: list[ChatMessage]) -> Any | None:
        user_text = next((m.content for m in reversed(messages) if m.role == "user"), "")
        for key in sorted(self.canned, key=len, reverse=True):
            if key in user_text:
                return self.canned[key]
        return None

    def _complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None,
        max_tokens: int | None,
        response_schema: type[BaseModel] | None,
        strict: bool = False,
    ) -> LLMResponse:
        self.calls.append(messages)
        digest = self._digest(messages)
        canned = self._find_canned(messages)
        if canned is not None:
            if isinstance(canned, BaseModel):
                content = canned.model_dump_json()
            elif isinstance(canned, dict):
                content = json.dumps(canned, ensure_ascii=False)
            else:
                content = str(canned)
        elif response_schema is not None:
            content = json.dumps(synthesize_from_schema(response_schema.model_json_schema(), digest))
        else:
            content = f"[mock:{digest[:12]}] Deterministic mock response. Configure GROQ_API_KEY for real output."
        prompt_tokens = sum(len(m.content.split()) for m in messages)
        completion_tokens = len(content.split())
        return LLMResponse(
            content=content,
            provider=self.name,
            model=self.model,
            usage=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
            ),
            latency_ms=0.0,
        )


def synthesize_from_schema(schema: dict[str, Any], seed: str) -> Any:
    """Build a deterministic value that satisfies a (Pydantic-generated) JSON Schema."""
    defs = schema.get("$defs", {})
    counter = [0]

    def token() -> int:
        counter[0] += 1
        return int(hashlib.sha256(f"{seed}:{counter[0]}".encode()).hexdigest()[:8], 16)

    def build(node: dict[str, Any], name: str = "value") -> Any:
        if "$ref" in node:
            return build(defs[node["$ref"].split("/")[-1]], name)
        if "const" in node:
            return node["const"]
        if "enum" in node:
            return node["enum"][token() % len(node["enum"])]
        if "default" in node:
            return node["default"]
        for key in ("anyOf", "oneOf"):
            if key in node:
                options = [o for o in node[key] if o.get("type") != "null"] or node[key]
                return build(options[0], name)
        if "allOf" in node:
            return build(node["allOf"][0], name)
        kind = node.get("type", "object")
        if isinstance(kind, list):
            kind = next((k for k in kind if k != "null"), "null")
        if kind == "object":
            props = node.get("properties", {})
            return {key: build(sub, key) for key, sub in props.items()}
        if kind == "array":
            count = max(node.get("minItems", 1), 1)
            return [build(node.get("items", {}), name) for _ in range(count)]
        if kind == "string":
            fmt = node.get("format")
            if fmt == "date":
                return "2026-01-15"
            if fmt == "date-time":
                return "2026-01-15T09:00:00"
            value = f"mock_{name}_{token() % 10000:04d}"
            if "minLength" in node and len(value) < node["minLength"]:
                value = value.ljust(node["minLength"], "x")
            if "maxLength" in node:
                value = value[: node["maxLength"]]
            return value
        if kind in ("integer", "number"):
            low = node.get("minimum", node.get("exclusiveMinimum", 0))
            high = node.get("maximum", node.get("exclusiveMaximum", low + 100))
            if "exclusiveMinimum" in node:
                low = low + (1 if kind == "integer" else 0.01)
            if "exclusiveMaximum" in node:
                high = high - (1 if kind == "integer" else 0.01)
            if kind == "integer":
                return int(low) + token() % (int(high) - int(low) + 1) if high >= low else int(low)
            return round(low + (token() % 1000) / 1000 * (high - low), 4)
        if kind == "boolean":
            return token() % 2 == 0
        return None

    return build(schema)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Return the provider selected by ``LLM_MODE`` (``auto`` falls back to mock)."""
    settings = settings or get_settings()
    mode = settings.effective_llm_mode
    if mode is LLMMode.GROQ:
        provider: LLMProvider = GroqProvider(settings)
    else:
        provider = MockLLMProvider()
    logger.info("LLM provider: %s (model=%s)", provider.name, provider.model)
    return provider
