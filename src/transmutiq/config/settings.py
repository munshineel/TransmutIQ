"""Application settings loaded from environment variables and an optional `.env` file.

Secrets (the Groq API key) are held as ``SecretStr`` so they never appear in
``repr()``, logs or exception messages.
"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/transmutiq/config/settings.py -> project root is three parents above the package dir.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]


class LLMMode(str, Enum):
    """How the LLM provider is chosen."""

    AUTO = "auto"  # Groq when a key is configured, otherwise mock
    GROQ = "groq"  # always Groq; error if no key
    MOCK = "mock"  # always the deterministic mock provider


class Settings(BaseSettings):
    """Central, typed configuration for TransmutIQ."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Environment ---
    transmutiq_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    random_seed: int = Field(default=42)

    # --- LLM ---
    llm_mode: LLMMode = Field(default=LLMMode.AUTO)
    groq_api_key: SecretStr | None = Field(default=None)
    # Verified against GET https://api.groq.com/openai/v1/models on 2026-11-30.
    groq_model: str = Field(default="openai/gpt-oss-120b")
    groq_fallback_model: str | None = Field(default="openai/gpt-oss-20b")
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=2048, gt=0)
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_max_retries: int = Field(default=4, ge=0, le=10)
    llm_retry_base_delay_seconds: float = Field(default=1.0, ge=0)

    # --- Paths (overridable, default to the repository layout) ---
    project_root: Path = Field(default=PROJECT_ROOT)
    # Stage 2: persistent DuckDB warehouse. Relative paths resolve against project_root.
    duckdb_path: Path = Field(default=Path("data") / "transmutiq.duckdb")

    @field_validator("groq_api_key", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level: {value}")
        return value

    # --- Derived helpers ---
    @property
    def has_groq_credentials(self) -> bool:
        return self.groq_api_key is not None and bool(self.groq_api_key.get_secret_value())

    @property
    def effective_llm_mode(self) -> LLMMode:
        """Resolve AUTO to the concrete provider that will be used."""
        if self.llm_mode is LLMMode.AUTO:
            return LLMMode.GROQ if self.has_groq_credentials else LLMMode.MOCK
        return self.llm_mode

    @property
    def data_dir(self) -> Path:
        return self.project_root / "data"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def ground_truth_dir(self) -> Path:
        return self.data_dir / "ground_truth"

    @property
    def protected_dirs(self) -> tuple[Path, ...]:
        """Evaluation-only directories that operational pipelines must never read."""
        return (self.ground_truth_dir,)

    @property
    def exports_dir(self) -> Path:
        return self.project_root / "exports"

    @property
    def database_path(self) -> Path:
        """Absolute path of the DuckDB warehouse (``DUCKDB_PATH`` overrides the default)."""
        path = Path(self.duckdb_path)
        return path if path.is_absolute() else self.project_root / path

    @property
    def sql_dir(self) -> Path:
        return self.project_root / "sql"

    def safe_summary(self) -> dict[str, object]:
        """A loggable summary that never contains secret values."""
        return {
            "env": self.transmutiq_env,
            "llm_mode": self.llm_mode.value,
            "effective_llm_mode": self.effective_llm_mode.value,
            "groq_model": self.groq_model,
            "groq_fallback_model": self.groq_fallback_model,
            "groq_api_key_configured": self.has_groq_credentials,
            "random_seed": self.random_seed,
            "log_level": self.log_level,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
