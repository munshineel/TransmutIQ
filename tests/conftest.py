"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from transmutiq.config.settings import Settings, get_settings

FAKE_KEY = "gsk_" + "test" * 10  # built at runtime so the secret scanner never matches source


@pytest.fixture(autouse=True)
def _isolate_settings(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent of the developer's real .env / environment (except live tests)."""
    get_settings.cache_clear()
    if request.node.get_closest_marker("live"):
        return
    for var in ("GROQ_API_KEY", "LLM_MODE", "GROQ_MODEL", "GROQ_FALLBACK_MODEL", "LOG_LEVEL", "RANDOM_SEED",
                "DUCKDB_PATH"):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()


def make_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


@pytest.fixture(scope="session")
def dataset():  # -> SyntheticDataset
    from transmutiq.data_generation.generator import NordWerkGenerator

    return NordWerkGenerator(seed=42).generate()


@pytest.fixture(scope="session")
def stage1_dataset():  # -> Stage1Dataset (default configuration, seed 42)
    from transmutiq.data_generation.stage1.generator import generate_dataset

    return generate_dataset()


@pytest.fixture(scope="session")
def stage1_small():  # -> Stage1Dataset (small profile for fast round-trip tests)
    from transmutiq.data_generation.stage1.config import SMALL_PROFILE, GenerationConfig
    from transmutiq.data_generation.stage1.generator import generate_dataset

    return generate_dataset(GenerationConfig(**SMALL_PROFILE))
