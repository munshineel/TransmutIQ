"""Stage 10: reproducible setup, non-destructive demo rebuilds, reproducibility manifest, Groq-less operation,
handover documentation."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(f"stage10_{name}", ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- demo rebuilds never lose user data ------------------------------------------------------------------------


def test_backup_copies_existing_warehouse_and_keeps_the_newest_five(tmp_path) -> None:  # type: ignore[no-untyped-def]
    demo = _load_script("run_demo")
    db = tmp_path / "transmutiq.duckdb"
    backups = tmp_path / "backups"
    assert demo.backup_existing(db, backups) is None  # nothing to back up on a first run
    db.write_bytes(b"warehouse-v0")
    made = []
    for i in range(7):
        db.write_bytes(f"warehouse-v{i}".encode())
        made.append(demo.backup_existing(db, backups, keep=5))
        time.sleep(0.002)
    kept = sorted(backups.glob("transmutiq-*.duckdb"))
    assert len(kept) == 5
    assert kept[-1].read_bytes() == b"warehouse-v6"
    assert db.read_bytes() == b"warehouse-v6"  # the original is copied, never moved


def test_demo_ends_with_the_reproducibility_manifest(tmp_path) -> None:  # type: ignore[no-untyped-def]
    demo = _load_script("run_demo")
    steps = demo.demo_steps(tmp_path / "x.duckdb", regenerate=False)
    assert steps[-1][1][0] == "scripts/build_reproducibility_manifest.py"
    assert "--no-backup" in (ROOT / "scripts" / "run_demo.py").read_text(encoding="utf-8")
    assert "data/backups/" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_reproducibility_manifest_records_build_without_secrets(full_warehouse, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import socket

    def blocked(self, address):  # type: ignore[no-untyped-def]
        raise OSError(f"network disabled in this test: {address}")

    monkeypatch.setattr(socket.socket, "connect", blocked)  # the manifest must be built fully offline
    placeholder = "-".join(["placeholder", "credential", "value"])
    monkeypatch.setenv("GROQ_API_KEY", placeholder)
    manifest_mod = _load_script("build_reproducibility_manifest")
    if hasattr(manifest_mod.get_settings, "cache_clear"):
        manifest_mod.get_settings.cache_clear()
    data = manifest_mod.build_manifest(full_warehouse.db_path)
    text = json.dumps(data)
    assert placeholder not in text
    assert data["configuration"]["random_seed"] == 42
    assert data["python"]["version"].startswith("3.")
    assert data["packages"]["duckdb"] and data["packages"]["streamlit"]
    schemas = data["warehouse"]["schemas"]
    assert schemas["bronze"]["tables"] == 16 and schemas["silver"]["tables"] == 17 and schemas["gold"]["tables"] == 60
    assert data["synthetic_data"]["manifest_sha256"]
    assert all(set(f) == {"path", "bytes", "sha256"} for f in data["exports"]["files"])
    out = tmp_path / "m.json"
    assert manifest_mod.main(["--db-path", str(full_warehouse.db_path), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["git"]


# --- Windows scripts ------------------------------------------------------------------------------------------


def test_setup_script_is_idempotent_and_never_overwrites_user_files() -> None:
    ps1 = (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="utf-8")
    assert 'if (-not (Test-Path ".env"))' in ps1 and ".env already exists - left unchanged" in ps1
    assert "-not $RebuildDemo" in ps1 and "[switch]$RebuildDemo" in ps1
    assert "Remove-Item" not in ps1.split("Fail ", 1)[0]  # nothing is deleted before failures are reported
    assert "Resolve-Path (Join-Path $PSScriptRoot" in ps1  # works from any working directory
    assert "WINDOWS_INSTALLATION.md" in ps1
    for bat in ("run_app.bat", "run_demo.bat", "run_tests.bat"):
        text = (ROOT / "scripts" / bat).read_text(encoding="utf-8")
        assert 'cd /d "%~dp0\\.."' in text and "setup_windows.ps1" in text, bat


def test_ci_executes_the_windows_scripts() -> None:
    yml = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    job = yml.split("windows-setup:", 1)[1]
    assert "runs-on: windows-latest" in job
    for needle in ("setup_windows.ps1 -Python 3.11", "user-edit-marker", "-RebuildDemo", "data\\backups",
                   "run_tests.bat", "_stcore/health", "run_chatbot.py"):
        assert needle in job, needle


# --- Groq stays optional ---------------------------------------------------------------------------------------


def test_chatbot_cli_reports_missing_groq_key_cleanly(full_warehouse) -> None:  # type: ignore[no-untyped-def]
    env = {"PATH": "", "LLM_MODE": "groq", "GROQ_API_KEY": "", "PYTHONPATH": str(ROOT / "src"),
           "SYSTEMROOT": "C:\\Windows", "PYTHONUTF8": "1"}
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_chatbot.py"), "--db-path",
                           str(full_warehouse.db_path), "--llm", "groq", "--ask", "Wo ist Rechnung INV-000341?"],
                          capture_output=True, text=True, cwd=ROOT, env=env, check=False, timeout=180)
    assert proc.returncode == 2
    assert "GROQ_API_KEY is not configured" in proc.stderr and "Traceback" not in proc.stderr
    assert "--llm off" in proc.stderr


def test_auto_mode_without_key_resolves_to_labelled_mock() -> None:
    from transmutiq.app.navigation import llm_status_label
    from transmutiq.config.settings import LLMMode, Settings

    settings = Settings(llm_mode="auto", groq_api_key="")
    assert settings.effective_llm_mode is LLMMode.MOCK
    assert "mock" in llm_status_label(settings)


# --- handover documentation -------------------------------------------------------------------------------------

HANDOVER_DOCS = ["docs/FINAL_HANDOVER_GUIDE.md", "docs/FINAL_RELEASE_CHECKLIST.md",
                 "docs/guides/WINDOWS_INSTALLATION.md", "docs/DEPENDENCY_LICENSE_AUDIT.md",
                 "docs/reproducibility/REFERENCE_BUILD.md"]


@pytest.mark.parametrize("rel", HANDOVER_DOCS)
def test_handover_document_exists(rel: str) -> None:
    path = ROOT / rel
    assert path.is_file() and path.stat().st_size > 1000, rel


def test_handover_guide_covers_every_stage_and_required_topic() -> None:
    text = (ROOT / "docs" / "FINAL_HANDOVER_GUIDE.md").read_text(encoding="utf-8")
    for stage in range(11):
        assert re.search(rf"(?:Stage |\| ){stage}\b", text), f"stage {stage} missing"
    for topic in ("Windows installation", "Offline", "Environment configuration", "Synthetic data", "DuckDB",
                  "Groq", "Export", "Troubleshooting", "Known limitations", "Maintaining"):
        assert topic.lower() in text.lower(), topic


def test_release_checklist_has_every_section_with_checkboxes() -> None:
    text = (ROOT / "docs" / "FINAL_RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
    for section in ("Installation", "Reproducibility", "Security", "Dependencies", "Tests", "Application",
                    "Documentation", "Screenshots", "Presentation", "GitHub release", "Final handover"):
        assert re.search(rf"^## .*{section}", text, flags=re.M), section
    assert text.count("- [x]") + text.count("- [ ]") >= 40


def test_dependency_audit_lists_every_declared_package_with_licence() -> None:
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = [re.split(r"[<>=!~\[ ]", s, maxsplit=1)[0].lower()
                for s in project["dependencies"] + project["optional-dependencies"]["dev"]]
    audit = (ROOT / "docs" / "DEPENDENCY_LICENSE_AUDIT.md").read_text(encoding="utf-8").lower()
    for name in declared:
        assert f"| {name} |" in audit, name
    assert "agpl" in audit and "not legal advice" in audit


def test_version_is_the_stage10_patch_release() -> None:
    import transmutiq

    assert transmutiq.__version__ == "1.0.1"
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [1.0.1]" in changelog and "## [1.0.0]" in changelog


# --- hosted deployment bootstrap (Streamlit Community Cloud) ---------------------------------------------------


def test_auto_build_only_on_hosted_deployments(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from transmutiq.app.bootstrap import auto_build_enabled, build_command, ensure_warehouse

    assert auto_build_enabled(Path("/mount/src/transmutiq"), env={}) is True  # Streamlit Community Cloud checkout
    assert auto_build_enabled(Path("/home/me/TransmutIQ"), env={}) is False  # local: unchanged behaviour
    assert auto_build_enabled(Path("/home/me/TransmutIQ"), env={"TRANSMUTIQ_AUTO_BUILD": "1"}) is True
    assert auto_build_enabled(Path("/mount/src/x"), env={"TRANSMUTIQ_AUTO_BUILD": "0"}) is False
    cmd = build_command(tmp_path / "w.duckdb")
    assert cmd[1].endswith("run_demo.py") and "--no-backup" in cmd and "--launch" not in cmd
    existing = tmp_path / "exists.duckdb"
    existing.write_bytes(b"x")
    ensure_warehouse(existing)  # present: returns without building
    assert (ROOT / "packages.txt").read_text(encoding="utf-8").split() == ["graphviz"]
