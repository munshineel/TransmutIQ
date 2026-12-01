"""Helpers for the Stage 8 tests: a complete Stage 2-6 warehouse and Streamlit page runners."""

from __future__ import annotations

import contextlib
import io
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from transmutiq.config.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "invoices" / "stage5_samples"


@dataclass
class FullWarehouse:
    root: Path
    db_path: Path


def build_full_warehouse(prioritization_db: Path, root: Path) -> FullWarehouse:
    """Stage 2-4 warehouse copy + Stage 5 sample results (OCR off for speed) + an offline Stage 6 run."""
    from transmutiq.agents.pipeline import AgentRunOptions, run_agent
    from transmutiq.document_intelligence.cli import main as docs_main

    root.mkdir(parents=True, exist_ok=True)
    db = root / "full.duckdb"
    shutil.copy2(prioritization_db, db)
    with contextlib.redirect_stdout(io.StringIO()):
        code = docs_main(["--input-dir", str(SAMPLES), "--output-dir", str(root / "docs_out"), "--db-path", str(db),
                          "--reference-date", "2026-06-30", "--ocr", "off"])
    assert code == 0, f"Stage 5 CLI exit code {code}"
    res = run_agent(AgentRunOptions(db_path=db, output_dir=root / "agent_out", skip_exports=True),
                    Settings(_env_file=None, project_root=ROOT))  # type: ignore[call-arg]
    assert res.ok, res.error
    return FullWarehouse(root, db)


def copy_full(full: FullWarehouse, dst_root: Path) -> Path:
    dst_root.mkdir(parents=True, exist_ok=True)
    dst = dst_root / "copy.duckdb"
    shutil.copy2(full.db_path, dst)
    return dst


def page_script(module: str) -> str:
    return (
        "import streamlit as st\n"
        "from transmutiq.app import theme\n"
        "from transmutiq.app.state import context\n"
        f"from transmutiq.app.views import {module} as v\n"
        "st.markdown(theme.CSS, unsafe_allow_html=True)\n"
        "v.render(context())\n")


def run_page(module: str, db: Path, monkeypatch: Any, timeout: int = 180):  # type: ignore[no-untyped-def]
    from streamlit.testing.v1 import AppTest

    from transmutiq.config.settings import get_settings

    monkeypatch.setenv("DUCKDB_PATH", str(db))
    get_settings.cache_clear()
    at = AppTest.from_string(page_script(module), default_timeout=timeout)
    return at.run()


SNAPSHOT = date(2026, 6, 30)
