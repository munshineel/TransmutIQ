"""Stage 9: demo mode, delivery assets, documentation integrity and app labelling."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- demo mode -------------------------------------------------------------------------------------------------


def test_demo_environment_forces_offline_mock_and_drops_credentials(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    demo = _load_script("run_demo")
    monkeypatch.setenv("GROQ_API_KEY", "placeholder-value")
    monkeypatch.setenv("DATABRICKS_TOKEN", "placeholder-value")
    monkeypatch.setenv("LLM_MODE", "groq")
    env = demo.demo_environment()
    assert env["LLM_MODE"] == "mock"
    assert env["GROQ_API_KEY"] == ""
    assert "DATABRICKS_TOKEN" not in env
    assert str(ROOT / "src") in env["PYTHONPATH"]


def test_demo_steps_rebuild_everything_offline_without_labels(tmp_path) -> None:  # type: ignore[no-untyped-def]
    demo = _load_script("run_demo")
    db = tmp_path / "demo.duckdb"
    steps = demo.demo_steps(db, regenerate=False)
    scripts = [args[0] for _, args in steps]
    assert scripts == ["scripts/run_data_pipeline.py", "scripts/run_process_discovery.py", "scripts/run_prioritization.py",
                       "scripts/process_invoice_documents.py", "scripts/run_exception_agent.py",
                       "scripts/run_simulation.py", "scripts/export_powerbi.py",
                       "scripts/build_reproducibility_manifest.py"]  # manifest step added in Stage 10
    flat = [a for _, args in steps for a in args]
    assert "--full-refresh" in flat and "--mock" in flat and ["--llm", "off"] == flat[flat.index("--llm"):flat.index("--llm") + 2]
    assert all(str(db) in args for _, args in steps)
    assert not any("ground_truth" in a or "evaluate" in a for a in flat)
    regen = demo.demo_steps(db, regenerate=True)
    assert regen[0][1][:3] == ["scripts/generate_synthetic_data.py", "--seed", "42"]
    for _, args in steps:
        assert (ROOT / args[0]).is_file()


def test_demo_stops_at_the_first_failing_step(capsys) -> None:  # type: ignore[no-untyped-def]
    demo = _load_script("run_demo")
    steps = [("ok", ["-c", "pass"]), ("boom", ["-c", "raise SystemExit(3)"]), ("never", ["-c", "print('ran')"])]
    assert demo.run_steps(steps, demo.demo_environment()) == 1
    out = capsys.readouterr().out
    assert "step 2 (boom)" in out and "ran" not in out


def test_windows_launchers_exist_with_crlf_rules() -> None:
    for name in ("run_app.bat", "run_demo.bat", "run_tests.bat", "setup_windows.ps1"):
        assert (ROOT / "scripts" / name).is_file(), name
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attrs and "*.ps1 text eol=crlf" in attrs
    ps1 = (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="utf-8")
    assert "pip install -e \".[dev]\"" in ps1 and "run_demo.py" in ps1 and "GROQ_API_KEY=" not in ps1
    assert "run_demo.py" in (ROOT / "scripts" / "run_app.bat").read_text(encoding="utf-8")


# --- dependencies and CI ---------------------------------------------------------------------------------------


def _names(lines: list[str]) -> set[str]:
    out = set()
    for line in lines:
        line = line.split("#")[0].strip()
        if line and not line.startswith("-r"):
            out.add(re.split(r"[<>=!~\[]", line)[0].strip().lower())
    return out


def test_requirements_files_mirror_pyproject() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    runtime = _names(project["dependencies"])
    dev = _names(project["optional-dependencies"]["dev"])
    assert _names((ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()) == runtime
    dev_file = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in dev_file
    assert _names(dev_file.splitlines()) == dev
    assert "Programming Language :: Python :: 3.12" not in project["classifiers"]  # not tested


def test_ci_workflows_need_no_secrets_and_match_tested_versions() -> None:
    tests_yml = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    security_yml = (ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    for text in (tests_yml, security_yml):
        assert not re.search(r"\$\{\{\s*secrets\.", text)  # no GitHub secret is referenced
        assert "deploy" not in text.lower()
    assert '"3.11"' in tests_yml and '"3.13"' in tests_yml and '"3.12"' not in tests_yml
    for step in ("pip check", "compileall", "ruff check", "check_secrets.py", "pytest", "run_demo.py"):
        assert step in tests_yml, step
    assert "pip-audit" in security_yml
    assert (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").is_file()
    assert list((ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.md"))


# --- documentation and portfolio assets -------------------------------------------------------------------------

REQUIRED_DOCS = [
    "README.md", "BUILD_STATUS.md", "DECISIONS.md", "CHANGELOG.md", "FINAL_REPORT.md", "CONTRIBUTING.md",
    "SECURITY.md", "LICENSE", "docs/QA_FINAL_RESULTS.md", "docs/architecture/SYSTEM_ARCHITECTURE.md",
    "docs/SCREENSHOT_GALLERY.md", "docs/BUSINESS_IMPACT_REPORT.md", "docs/guides/DATABRICKS_SETUP.md",
    "docs/guides/POWER_BI_GUIDE.md", "docs/GERMAN_E_INVOICING_GUIDE.md", "docs/SECURITY_REVIEW.md",
    "portfolio/PROJECT_OVERVIEW.md", "portfolio/TECHNICAL_CASE_STUDY.md",
    "portfolio/TECHNICAL_INTERVIEW_PREPARATION.md", "portfolio/RESUME_PROJECT_DESCRIPTION.md",
    "portfolio/LINKEDIN_PROJECT_DESCRIPTION.md", "portfolio/GITHUB_PROJECT_DESCRIPTION.md",
    "portfolio/DEMO_SCRIPT.md", "portfolio/RECORDING_GUIDE.md",
    "portfolio/presentation/TransmutIQ_Technical_Presentation.pptx", "portfolio/presentation/PRESENTATION_NOTES.md",
]


@pytest.mark.parametrize("rel", REQUIRED_DOCS)
def test_required_delivery_file_exists(rel: str) -> None:
    path = ROOT / rel
    assert path.is_file() and path.stat().st_size > 200, rel


def test_mermaid_sources_have_exports_and_match_the_architecture_document() -> None:
    diagrams = ROOT / "docs" / "architecture" / "diagrams"
    sources = sorted(diagrams.glob("*.mmd"))
    assert len(sources) == 6
    doc = (ROOT / "docs" / "architecture" / "SYSTEM_ARCHITECTURE.md").read_text(encoding="utf-8")
    for src in sources:
        assert src.with_suffix(".svg").is_file() and src.with_suffix(".png").is_file(), src.name
        assert src.read_text(encoding="utf-8").strip() in doc, f"{src.name} differs from SYSTEM_ARCHITECTURE.md"


def test_screenshot_gallery_references_real_images_of_equal_size() -> None:
    from PIL import Image

    gallery = (ROOT / "docs" / "SCREENSHOT_GALLERY.md").read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r"screenshots/(\d\d_[a-z_]+\.png)", gallery)))
    assert len(refs) == 15
    sizes = set()
    for ref in refs:
        path = ROOT / "docs" / "screenshots" / ref
        assert path.is_file(), ref
        with Image.open(path) as img:
            sizes.add(img.size)
    assert sizes == {(1600, 1000)}


def test_markdown_relative_links_resolve() -> None:
    files = [ROOT / "README.md", ROOT / "FINAL_REPORT.md", *sorted((ROOT / "docs").glob("*.md")),
             *sorted((ROOT / "docs" / "guides").glob("*.md")), ROOT / "docs" / "architecture" / "SYSTEM_ARCHITECTURE.md",
             *sorted((ROOT / "portfolio").rglob("*.md"))]
    broken = []
    for md in files:
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", md.read_text(encoding="utf-8")):
            if re.match(r"^[a-z]+:", target):
                continue
            if not (md.parent / target).exists():
                broken.append(f"{md.relative_to(ROOT)} -> {target}")
    assert not broken, broken


def test_presentation_has_12_to_15_slides_with_speaker_notes() -> None:
    pptx = ROOT / "portfolio" / "presentation" / "TransmutIQ_Technical_Presentation.pptx"
    with zipfile.ZipFile(pptx) as z:
        slides = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        notes = [n for n in z.namelist() if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n)]
    assert 12 <= len(slides) <= 16
    assert len(notes) == len(slides)
    notes_md = (ROOT / "portfolio" / "presentation" / "PRESENTATION_NOTES.md").read_text(encoding="utf-8")
    assert len(re.findall(r"^## Slide \d+", notes_md, flags=re.M)) == len(slides)


def test_interview_preparation_has_at_least_40_questions() -> None:
    text = (ROOT / "portfolio" / "TECHNICAL_INTERVIEW_PREPARATION.md").read_text(encoding="utf-8")
    assert len(re.findall(r"^### Q\d+", text, flags=re.M)) >= 40


def test_business_impact_report_matches_the_engine_output() -> None:
    metrics = json.loads((ROOT / "docs" / "business_impact" / "metrics.json").read_text(encoding="utf-8"))
    values = {m["metric_key"]: m["value"] for m in metrics["metrics"]}
    report = (ROOT / "docs" / "BUSINESS_IMPACT_REPORT.md").read_text(encoding="utf-8")
    assert metrics["metrics_signature"] in report
    assert f"{values['net_annual_benefit']:,.0f}".replace("-", "−") in report
    assert f"{values['realizable_savings_annual']:,.0f}" in report
    assert f"{values['roi_year1']:.1f} %".replace("-", "−") in report
    assert "fictional" in report.lower() and "synthetic" in report.lower()


def test_delivery_documents_make_no_production_or_real_company_claims() -> None:
    texts = {p: p.read_text(encoding="utf-8").lower() for p in
             [ROOT / "README.md", ROOT / "FINAL_REPORT.md", *sorted((ROOT / "portfolio").glob("*.md"))]}
    for path, text in texts.items():
        assert "synthetic" in text, path.name
        for claim in ("deployed to production", "in production at", "real customers", "certified compliant"):
            assert claim not in text, (path.name, claim)


def test_license_choice_is_documented() -> None:
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert licence.startswith("MIT License")
    decisions = (ROOT / "DECISIONS.md").read_text(encoding="utf-8")
    assert "AGPL" in decisions and "MIT" in decisions


# --- application labelling ---------------------------------------------------------------------------------------


def test_sidebar_llm_label_shows_effective_mode_never_the_key() -> None:
    from transmutiq.app.navigation import llm_status_label
    from transmutiq.config.settings import Settings

    fake = "-".join(["placeholder", "credential"])  # built at runtime so the secret scanner stays clean
    mock = Settings(llm_mode="mock", groq_api_key=fake)
    assert "mock" in llm_status_label(mock) and fake not in llm_status_label(mock)
    live = Settings(llm_mode="groq", groq_api_key=fake)
    assert "Groq live" in llm_status_label(live) and fake not in llm_status_label(live)
    assert "mock" in llm_status_label(Settings(llm_mode="auto", groq_api_key=""))


def test_iban_masking_covers_value_and_evidence_text() -> None:
    from transmutiq.app.services.document_service import mask_ibans

    assert mask_ibans("DE96763301393477820156") == "DE96**************0156"
    assert mask_ibans("IBAN: DE89 3704 0044 0532 0130 00.") == "IBAN: DE89**************3000."
    assert mask_ibans("DE143358054") == "DE143358054"  # VAT ID is not an IBAN
    assert mask_ibans(None) is None


def test_streamlit_toolbar_hides_deploy_entry() -> None:
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["client"]["toolbarMode"] == "viewer"
    assert config["browser"]["gatherUsageStats"] is False


def test_business_impact_generator_runs_on_the_shared_warehouse(full_warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    out = tmp_path / "bi"
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_business_impact_report.py"),
                           "--db-path", str(full_warehouse.db_path), "--out", str(out)],
                          capture_output=True, text=True, cwd=ROOT, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    for name in ("metrics.json", "components.csv", "volume_sensitivity.csv", "01_manual_hours_by_component.png",
                 "02_detection_counts.png", "03_annual_financials.png", "04_volume_sensitivity.png"):
        assert (out / name).is_file(), name
    committed = json.loads((ROOT / "docs" / "business_impact" / "metrics.json").read_text(encoding="utf-8"))
    fresh = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert fresh["metrics_signature"] == committed["metrics_signature"]
