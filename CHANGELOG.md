# Changelog

All notable changes to TransmutIQ. Dates are UTC. The project follows [Semantic Versioning](https://semver.org/)
from 1.0.0 on. `v1.0.0` is the published release of the Stage 9 state (commit `1d6db04`). Stages 0–8 were developed under version 0.1.0; their details are in
[BUILD_STATUS.md](BUILD_STATUS.md) and [DECISIONS.md](DECISIONS.md).

## [1.0.1] — 2026-12-01 — Stage 10: final readiness, reproducibility and handover

### Added
- `scripts/build_reproducibility_manifest.py`, run as the last step of every demo build (commit, Python, packages,
  seed, LLM mode, row counts, metrics signature, export hashes) → `exports/reproducibility_manifest.json`.
- `constraints/py311-tested.txt`, `constraints/py313-tested.txt` (exact tested versions, optional `-c`).
- `scripts/verify_app_e2e.py`: optional Playwright check of all 8 pages and 26 interactions (upload, extraction,
  agent re-run, review, chatbot, assumptions, save run, downloads, Power BI export).
- `scripts/generate_dependency_inventory.py` and `docs/DEPENDENCY_LICENSE_AUDIT.md`.
- `docs/FINAL_HANDOVER_GUIDE.md`, `docs/FINAL_RELEASE_CHECKLIST.md`, `docs/guides/WINDOWS_INSTALLATION.md` (with
  recovery), `docs/reproducibility/` (reference build).
- CI job `windows-setup`: runs `setup_windows.ps1` (first run, idempotent re-run, `-RebuildDemo`), `run_tests.bat`,
  an app start and the chatbot on a Windows runner.
- Stage 10 tests (`tests/test_stage10_handover.py`).

### Changed
- `setup_windows.ps1` is idempotent and non-destructive: it never overwrites `.env`, builds the warehouse only if
  missing (`-RebuildDemo` / `-SkipDemo`), prints the Python version, gives recovery hints and works from any folder.
- `run_demo.py` backs up an existing warehouse to `data/backups/` (newest 5 kept; `--no-backup`).
- `.bat` launchers check for `.venv` and the installed package and point to setup.
- LICENSE third-party notice now names cvxopt (GPL-3.0-or-later) and states that MIT does not override dependency licences.
- Version 1.0.1.

### Fixed
- `run_chatbot.py --llm groq` without a key printed a traceback; it now exits with code 2 and a clear message.

## [1.0.0] — 2026-12-01 — Stage 9: integration, QA and portfolio delivery

### Added
- Offline **demo mode**: `scripts/run_demo.py` (`--launch`, `--regenerate-data`), plus `run_demo.bat`,
  `setup_windows.ps1`, `run_tests.bat` / `run_tests.sh`.
- **CI**: GitHub Actions `tests.yml` (Ubuntu 3.11/3.13, Windows 3.11) and `security.yml` (pip-audit, secret scan).
- **Architecture documentation** with six Mermaid diagrams and SVG/PNG exports (`docs/architecture/SYSTEM_ARCHITECTURE.md`).
- **Screenshot gallery** of 15 real captures from the running app, and the capture script.
- **Business impact report** generated from the simulation engine, with charts and volume sensitivity.
- **Guides**: Databricks setup (prepared, untested) with a PySpark example; a consolidated Power BI guide; a
  source-verified German e-invoicing guide.
- **Security review**, QA results, final report.
- **Portfolio package**: overview, technical case study, 45 interview questions, CV/LinkedIn/GitHub texts, demo
  script, recording guide, and a 15-slide presentation with editable source and speaker notes.
- `LICENSE` (MIT with a third-party notice), `CONTRIBUTING.md`, `SECURITY.md`, issue and PR templates.
- `requirements-dev.txt`; ruff configuration; Stage 9 regression tests.

### Changed
- Version 1.0.0. `requirements.txt` contains runtime dependencies only; the untested Python 3.12 classifier was removed.
- Sidebar shows the effective LLM mode (mock or Groq live), simulated decisions, Databricks "prepared, not
  connected" and Power BI "file export only".
- Power BI export: primary/foreign keys documented and verified; `agent_findings` includes `finding_id`.
- `run_app.bat` / `run_app.sh` build the demo data via `run_demo.py` when the database is missing.

### Fixed
- IBANs were shown unmasked in the evidence column of the Invoice Intelligence page.
- Streamlit's "Deploy" toolbar entry is hidden (`client.toolbarMode = "viewer"`).
- Sidebar buttons ("Clear conversation") were barely readable on the dark sidebar.
- Ruff correctness findings: unused variables and imports, and a dead duplicate dictionary key.
- Stage 8 offline test now allows loopback sockets, which asyncio needs on Windows.

### Removed
- The eight `docs/screenshots/stage8_*.png` files, superseded by the Stage 9 gallery.

## [0.1.0] — 2026-11-30 to 2026-12-01 — Stages 0–8

- Stage 0: architecture, configuration, LLM provider with mock. Stage 1: synthetic data with separate ground truth.
- Stage 2: DuckDB Bronze/Silver/Gold. Stage 3: LLM event extraction and pm4py discovery.
- Stage 4: automation scoring and ROI. Stage 5: document intelligence. Stage 6: exception agent, human review, audit.
- Stage 7: DE/EN chatbot. Stage 8: before/after simulation and the 8-page Streamlit application.
