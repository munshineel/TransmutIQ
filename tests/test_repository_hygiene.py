"""Secret exclusion, required files and documentation checks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _in_git_repo() -> bool:
    return subprocess.run(["git", "rev-parse"], cwd=ROOT, capture_output=True).returncode == 0


@pytest.mark.skipif(not _in_git_repo(), reason="not a git checkout")
def test_secret_scan_is_clean() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_secrets.py")], cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout


@pytest.mark.skipif(not _in_git_repo(), reason="not a git checkout")
@pytest.mark.parametrize("path", [".env", ".env.local", ".venv/x", "__pycache__/x.pyc", "x.duckdb", ".pytest_cache/x"])
def test_sensitive_and_generated_paths_ignored(path: str) -> None:
    assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0


@pytest.mark.skipif(not _in_git_repo(), reason="not a git checkout")
def test_env_example_not_ignored() -> None:
    assert subprocess.run(["git", "check-ignore", "-q", ".env.example"], cwd=ROOT).returncode == 1


def test_env_example_has_no_value_for_key() -> None:
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("GROQ_API_KEY="):
            assert line == "GROQ_API_KEY="


@pytest.mark.parametrize(
    "path",
    ["README.md", "PROJECT_BRIEF.md", "BUILD_STATUS.md", "DECISIONS.md", "requirements.txt",
     "pyproject.toml", ".env.example", ".gitignore",
     "docs/methodology/SYNTHETIC_DATA_METHODOLOGY.md", "docs/architecture/STAGE_1_DATA_MODEL.md",
     "scripts/generate_synthetic_data.py", "data/raw/manifest.json"]
    + [f"docs/claude_prompts/STAGE_{n}.md" for n in range(10)],
)
def test_required_files_exist(path: str) -> None:
    assert (ROOT / path).is_file()


def test_readme_discloses_synthetic_data() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8").lower()
    assert "synthetic" in text and "fictional" in text
