# Changelog

All notable changes to TransmutIQ. Dates are UTC. The project follows [Semantic Versioning](https://semver.org/)
from 1.0.0 on. Stages 0–8 were developed under version 0.1.0; their details are in
[BUILD_STATUS.md](BUILD_STATUS.md) and [DECISIONS.md](DECISIONS.md).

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
