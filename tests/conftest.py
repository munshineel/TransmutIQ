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


# ---------------------------------------------------------------------------
# Stage 2 (data platform) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def warehouse(tmp_path_factory: pytest.TempPathFactory):
    """A full-refresh pipeline run over the committed Stage 1 data, in an isolated temp directory."""
    from tests.stage2_support import Warehouse, build_warehouse

    root = tmp_path_factory.mktemp("stage2_warehouse")
    wh: Warehouse = build_warehouse(root)
    assert wh.result.ok, wh.result.error
    return wh


@pytest.fixture()
def raw_copy(tmp_path):
    """A writable copy of data/raw (Stage 1 operational tables + manifest) inside a temp project."""
    from tests.stage2_support import copy_raw

    return copy_raw(tmp_path / "project")


# ---------------------------------------------------------------------------
# Stage 3 (process discovery) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def discovery_run(warehouse, tmp_path_factory: pytest.TempPathFactory):
    """A mock-mode discovery run on a private copy of the Stage 2 warehouse (the session warehouse stays Stage 2-only)."""
    from tests.stage3_support import DiscoveryRun, copy_warehouse, run_mock_discovery

    root = tmp_path_factory.mktemp("stage3_discovery")
    db = copy_warehouse(warehouse.db_path, root)
    result = run_mock_discovery(db, root / "exports")
    assert result.ok, result.error
    return DiscoveryRun(root, db, root / "exports", result)


# ---------------------------------------------------------------------------
# Stage 4 (prioritisation) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def prioritization_run(discovery_run, tmp_path_factory: pytest.TempPathFactory):
    """A Stage 4 run with exports on a private copy of the Stage 3 warehouse."""
    from tests.stage3_support import copy_warehouse
    from tests.stage4_support import PrioritizationRun, run_stage4

    root = tmp_path_factory.mktemp("stage4_prioritization")
    db = copy_warehouse(discovery_run.db_path, root)
    result = run_stage4(db, root / "exports")
    assert result.ok, result.error
    return PrioritizationRun(root, db, root / "exports", result)


# ---------------------------------------------------------------------------
# Stage 5 (document intelligence) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def stage5_batch():
    """All committed Stage 5 samples processed once (real OCR availability, reference date 2026-06-30)."""
    from tests.stage5_support import run_sample_batch

    return run_sample_batch()


@pytest.fixture(scope="session")
def stage5_cli_run(tmp_path_factory: pytest.TempPathFactory):
    """The CLI run over the committed samples into a temporary output directory and DuckDB file."""
    from tests.stage5_support import run_cli

    return run_cli(tmp_path_factory.mktemp("stage5_cli"))


# ---------------------------------------------------------------------------
# Stage 6 (exception agent) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def agent_run(warehouse, tmp_path_factory: pytest.TempPathFactory):
    """A full offline operational agent run on a private copy of the Stage 2 warehouse."""
    from tests.stage6_support import AgentRun, copy_db, run_operational

    root = tmp_path_factory.mktemp("stage6_agent")
    db = copy_db(warehouse.db_path, root)
    result = run_operational(db, root / "exports")
    assert result.ok, result.error
    return AgentRun(root, db, root / "exports", result)


# ---------------------------------------------------------------------------
# Stage 8 (application and simulation) fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def full_warehouse(prioritization_run, tmp_path_factory: pytest.TempPathFactory):
    """Stage 2-4 warehouse + Stage 5 sample results + an offline Stage 6 run, in a private temp directory."""
    from tests.stage8_support import build_full_warehouse

    return build_full_warehouse(prioritization_run.db_path, tmp_path_factory.mktemp("stage8_full"))
