"""Stage 3 command line: argument validation and an end-to-end mock run through the script entry point."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.stage2_support import ROOT
from tests.stage3_support import copy_warehouse
from transmutiq.discovery.cli import build_parser, main


def test_mock_and_groq_are_mutually_exclusive() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--mock", "--groq"])


@pytest.mark.parametrize("argv", [["--limit", "-1"], ["--noise-threshold", "1.5"], ["--min-confidence", "2"]])
def test_invalid_values_are_rejected(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(argv)


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])
    assert not args.mock and not args.groq and args.limit is None and args.noise_threshold == 0.2


def test_script_runs_in_mock_mode(warehouse, tmp_path: Path) -> None:
    db = copy_warehouse(warehouse.db_path, tmp_path / "wh")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_process_discovery.py"), "--mock", "--db-path", str(db),
         "--output-dir", str(tmp_path / "out"), "--skip-visualizations", "--log-level", "WARNING"],
        capture_output=True, text=True, timeout=600, cwd=ROOT,
        env={**__import__("os").environ, "GROQ_API_KEY": "", "LLM_MODE": "mock"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "deterministic_rules" in proc.stdout or "Mock mode" in proc.stdout
    assert (tmp_path / "out" / "discovery_summary.json").is_file()
