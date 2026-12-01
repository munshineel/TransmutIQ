"""Python version, dependencies, imports and compilation."""

from __future__ import annotations

import compileall
import importlib
import importlib.metadata as md
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STAGE0_PACKAGES = ["groq", "pydantic", "pydantic-settings", "python-dotenv", "duckdb",
                   "pandas", "streamlit", "plotly", "pytest", "pytest-cov"]
SUBPACKAGES = ["config", "data_generation", "data_platform", "discovery", "prioritization",
               "document_intelligence", "agents", "chatbot", "simulation", "integrations"]


def test_python_version() -> None:
    assert sys.version_info >= (3, 11)


@pytest.mark.parametrize("package", STAGE0_PACKAGES)
def test_dependency_installed(package: str) -> None:
    assert md.version(package)


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports(name: str) -> None:
    assert importlib.import_module(f"transmutiq.{name}") is not None


def test_package_version() -> None:
    import transmutiq

    import tomllib

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert transmutiq.__version__ == declared == "1.0.1"


def test_all_sources_compile() -> None:
    for folder in ("src", "scripts", "app"):
        assert compileall.compile_dir(str(ROOT / folder), quiet=1, force=True), folder


def test_future_stage_dependencies_not_required() -> None:
    """Dependencies of stages not yet built must not be declared (pm4py arrived in Stage 3; lxml, pdfplumber
    and factur-x in Stage 5, which calls the Tesseract program directly instead of pytesseract)."""
    names = set()
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.add(line.split(">")[0].split("<")[0].split("=")[0].strip().lower())
    assert names, "requirements.txt is empty"
    assert not names & {"pytesseract", "scikit-learn"}
