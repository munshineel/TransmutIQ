# TransmutIQ — Final Handover Guide

For the next developer, reviewer or maintainer. **Version 1.0.1** (Stage 10, December 2026). Repository:
https://github.com/munshineel/TransmutIQ. All data is synthetic (fictional NordWerk GmbH). Agent decisions are
simulated. Financial figures are estimates. TransmutIQ is a portfolio project and has never been deployed for a company.

## 1. What TransmutIQ does

It takes an accounts-payable (AP) department through a finance transformation and implements each step:

- **Discover** the real invoice process: system events plus events extracted from e-mails and tickets by an LLM or
  a deterministic mock, mined with pm4py.
- **Prioritise** automation with measured metrics, weighted scoring, ROI and payback.
- **Automate** invoice reading (XRechnung, ZUGFeRD/Factur-X, PDF, OCR) and invoice checking: an explainable
  exception agent with human review, an audit trail and German supplier e-mail drafts. A German/English chatbot
  answers status questions from read-only SQL templates.
- **Measure** baseline vs assisted processing with a reproducible simulation.

Everything is shown in an eight-page Streamlit app that runs on a laptop without internet.

## 2. System architecture

Synthetic sources → DuckDB **Bronze → Silver → Gold** (SQL) → Python modules (discovery, prioritisation, document
intelligence, exception agent, chatbot, simulation) → Streamlit app and export packages. An LLM provider switches
between Groq (optional) and a deterministic mock; the LLM is advisory only. Evaluation labels (`data/ground_truth/`)
are read only by the separate evaluation package. Diagrams with sources:
[architecture/SYSTEM_ARCHITECTURE.md](architecture/SYSTEM_ARCHITECTURE.md).

## 3. The ten development stages

| Stage | Title | Main outputs | Record |
|---|---|---|---|
| 0 | Initialization and foundation | Package skeleton, settings, LLM provider with mock, first generator | BUILD_STATUS §0, ADR-001–012 |
| 1 | Synthetic company data and ground truth | 16 operational tables, sample documents, 283 separate labels, seed 42 | ADR-013–019 |
| 2 | Bronze/Silver/Gold data platform | DuckDB warehouse, SQL Gold, data quality, exports | ADR-020–029 |
| 3 | LLM-powered process discovery | Event extraction (Groq/mock), pm4py models, variants, waits, bottlenecks, rework | ADR-030–036 |
| 4 | Automation scoring and ROI | Metric library, weighted scores, ROI/payback/scenarios, Power BI-ready files | ADR-037–043 |
| 5 | Invoice document intelligence | Format detection, XML/PDF/OCR extraction, provenance, Decimal validation | ADR-044–050 |
| 6 | Exception agent | 66 rules, risk score, simulated decisions, human review, audit log, e-mail drafts, evaluation | ADR-051–058 |
| 7 | DE/EN chatbot | Rule-based intents, whitelisted read-only templates, validated optional LLM | ADR-059–065 |
| 8 | Simulation and Streamlit app | Before/after engine, append-only runs, 8 pages, Power BI layer | ADR-066–070 |
| 9 | Integration, QA, portfolio | Demo mode, CI, diagrams, screenshots, reports, guides, presentation | ADR-071–075 |
| 10 | Final readiness and handover | Idempotent Windows setup, backups, reproducibility manifest, offline and e2e verification, dependency/licence audit, this guide | ADR-076–080 |

The prompt for each stage is in `docs/claude_prompts/STAGE_N.md`; results are in `BUILD_STATUS.md`.

## 4. Technology stack

Python 3.11/3.13 · DuckDB + SQL · pandas · PyArrow · Pydantic / pydantic-settings · Groq SDK (optional) · pm4py (+ optional
Graphviz) · lxml · pdfplumber · pypdf · pypdfium2 · factur-x · Pillow · Tesseract (optional program) · Streamlit ·
Plotly · matplotlib · pytest · ruff · GitHub Actions. Versions and licences:
[DEPENDENCY_LICENSE_AUDIT.md](DEPENDENCY_LICENSE_AUDIT.md).

## 5. Repository structure

| Path | Content |
|---|---|
| `src/transmutiq/` | The package: `config`, `integrations` (LLM), `data_generation`, `data_platform`, `discovery`, `prioritization`, `document_intelligence`, `agents`, `evaluation`, `chatbot`, `simulation`, `app` |
| `sql/` | SQL per stage (`silver`, `gold`, `discovery`, `prioritization`, `document_intelligence`, `exception_agent`) and the prepared `databricks` scripts |
| `data/raw/` | Committed synthetic operational data plus `manifest.json` (SHA-256) |
| `data/invoices/` | Synthetic sample documents, including security edge cases |
| `data/ground_truth/` | Evaluation labels: **evaluation only** |
| `scripts/` | Stage CLIs, `run_demo.py`, Windows launchers, report/diagnostic tools |
| `tests/` | The pytest suite (offline) |
| `docs/` | Architecture, methodology, guides, reports, screenshots, this guide |
| `portfolio/` | Overview, case study, interview prep, demo script, presentation |
| `exports/`, `data/transmutiq.duckdb`, `data/backups/` | Generated, git-ignored |
| `.github/` | CI workflows, issue and PR templates |

## 6. Windows installation

```powershell
git clone https://github.com/munshineel/TransmutIQ.git
cd TransmutIQ
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
scripts\run_app.bat
```

Setup is idempotent: it never overwrites `.env` and builds the warehouse only if it is missing. Details, manual
steps and recovery: [guides/WINDOWS_INSTALLATION.md](guides/WINDOWS_INSTALLATION.md).

## 7. Offline execution

After installation, no internet is needed. Stage 10 verified this in a network namespace with **no route to the
internet**: synthetic data regeneration, warehouse build, mock discovery, scoring, document processing, the agent,
human review and audit-chain verification, the chatbot, the simulation, CSV/Parquet export read-back, the Streamlit
app on all 8 pages, and 26 browser interactions all completed. Only these need connectivity: `pip install` (once),
Groq calls (optional), `check_environment.py --live`, and pushing to GitHub. Without a key the app labels itself
"deterministic mock (offline) · no Groq calls".

## 8. Environment configuration

`.env` (from `.env.example`, git-ignored): `LLM_MODE` (`auto` | `mock` | `groq`), `GROQ_API_KEY` (optional),
`GROQ_MODEL` / `GROQ_FALLBACK_MODEL`, `DUCKDB_PATH` (default `data/transmutiq.duckdb`), `RANDOM_SEED` (42), plus
LLM timeouts and retries. `python scripts/check_environment.py` prints the effective settings without secrets.

## 9. Synthetic data generation

The committed data is the output of `python scripts/generate_synthetic_data.py --seed 42`. Regenerating it produces
byte-identical operational files; this was verified on fresh clones with Python 3.11 in Stages 9 and 10.
Regeneration rewrites `data/ground_truth/generation_metadata/run_metadata.json` (timestamp and package versions only);
run `git checkout -- data/ground_truth/generation_metadata/run_metadata.json` if you do not want that diff. Other sizes:
`--profile small` or the size options shown by `--help`.

## 10. DuckDB preparation

`python scripts/run_demo.py` rebuilds everything in order: pipeline `--full-refresh` → discovery `--mock` →
prioritisation → documents (no LLM) → agent → simulation → Power BI export → reproducibility manifest. It copies
an existing warehouse to `data/backups/` first and keeps the newest 5. Individual steps: `run_data_pipeline.py`
(`--full-refresh`, incremental, `--validate-only`), `run_process_discovery.py`, `run_prioritization.py`,
`process_invoice_documents.py`, `run_exception_agent.py run|queue|review|show|verify-audit`, `run_simulation.py`,
`export_powerbi.py`. The pipeline is idempotent: Bronze replaces per load, so re-running never duplicates rows.

## 11. Application startup

`scripts\run_app.bat` (Windows) or `python -m streamlit run src/transmutiq/app/main.py`, then open
http://localhost:8501. The pages are Executive Overview, Process Discovery, Automation Opportunities, Invoice
Intelligence, AI Exception Agent, Invoice Chatbot, Business Impact and Data Platform. The sidebar shows the
warehouse, the LLM mode, synthetic data, simulated decisions, "Databricks prepared, not connected" and
"Power BI file export only". There is no Deploy button.

## 12. Test execution

`python -m pytest -q` (Windows: `scripts\run_tests.bat`). The suite is offline; one live Groq test runs only with
`RUN_LIVE_LLM_TESTS=1` and a key. Lint: `ruff check src scripts tests app`. Secret scan: `python scripts/check_secrets.py`.
Browser end-to-end check (optional Playwright): `python scripts/verify_app_e2e.py` (see its docstring). Results:
[QA_FINAL_RESULTS.md](QA_FINAL_RESULTS.md).

## 13. Mock versus real Groq

| | Mock (default without a key) | Groq (key present, or `LLM_MODE=groq`) |
|---|---|---|
| Stage 3 extraction | Deterministic rules | Groq JSON extraction, validated; bounded by `--limit` |
| Stage 5 assistance | Off by default (`--llm off`) | Optional, redacted text |
| Stage 6 narrative | Off or mock | Optional, after the decision, redacted |
| Stage 7 chatbot | Off by default | Optional intent fallback and rewording, validated |
| Labelling | Sidebar "deterministic mock"; CLIs print the mode | Sidebar "Groq live" |
| Missing key with Groq requested | — | Clear error and exit; **no silent fallback** |

Decisions, risk scores, SQL and financial figures never depend on the LLM.

## 14. Export locations

| Folder | Content |
|---|---|
| `exports/csv`, `exports/parquet` | Gold and stage datasets (read-back verified) |
| `exports/powerbi` | Business-friendly CSV, semantic model, keys, DAX, page spec ([guide](guides/POWER_BI_GUIDE.md)) |
| `exports/process_discovery` | Event log, pm4py maps (PNG/SVG with Graphviz, else DOT), reports |
| `exports/document_intelligence`, `exports/exception_agent` | Per-document JSON/CSV, agent outputs, evaluation report |
| `exports/simulation` | One JSON per saved simulation run |
| `exports/reproducibility_manifest.json` | Commit, Python, packages, seed, LLM mode, row counts, metrics signature, file hashes |

## 15. Troubleshooting

See the recovery table in [guides/WINDOWS_INSTALLATION.md §7](guides/WINDOWS_INSTALLATION.md). The usual causes are
a missing venv, a database locked by a running app, a busy port, or the optional Graphviz/Tesseract not being
installed.

## 16. GitHub repository usage

- `main` is the source of truth. CI (`tests.yml`) runs on every push: Ubuntu 3.11/3.13 and Windows 3.11 full suites,
  plus a Windows job that executes the setup scripts. `security.yml` runs pip-audit and the secret scan, also weekly.
- Releases: `v1.0.0` (Stage 9, commit `1d6db04`) is published. The Stage 10 state is versioned **1.0.1**. For the
  status of its tag and release, see [FINAL_RELEASE_CHECKLIST.md](FINAL_RELEASE_CHECKLIST.md).
- Contribution rules: [CONTRIBUTING.md](../CONTRIBUTING.md). Security reports: [SECURITY.md](../SECURITY.md).

## 17. Known limitations

- Synthetic data with clean planted errors: detection quality (P 0.99 / R 1.0) is an upper bound.
- XSD validation only (no KoSIT Schematron); no invoice issuing or inbound channel; not compliance software.
- Single-user local app without authentication; DuckDB has one writer.
- Groq is optional and was tested live only by the owner in Stages 7–8.
- Power BI and Databricks are prepared, not verified in those tools.
- The business case is negative at the synthetic volume (−EUR 17,116 per year).
- The pm4py AGPL-3.0 obligations apply to any distribution of the combined application (see the licence audit).

## 18. Maintaining and continuing the project

1. **Before any change:** `git pull`, re-run setup, then `python -m pytest -q`. Note the baseline.
2. **Keep the invariants** (CONTRIBUTING.md): labels evaluation-only, simulated decisions only, no LLM-generated SQL,
   offline-first, honest metric labels, Gold logic in SQL.
3. **Where to change things:** rules and thresholds in `agents/config.py` (export them with
   `run_exception_agent.py --write-default-config`); scoring and assumptions with `run_prioritization.py --write-default-config`;
   simulation assumptions with `run_simulation.py --write-default-config` or the Business Impact page; SQL in `sql/<stage>/`;
   app pages in `app/views/` and data access in `app/services/data_service.py` (approved schemas only).
4. **Record decisions** as new ADRs in `DECISIONS.md`, results in `BUILD_STATUS.md` and user-visible changes in `CHANGELOG.md`.
5. **Regenerate the documentation figures** when the UI or the numbers change: `scripts/generate_business_impact_report.py`,
   `scripts/capture_screenshots.py`, mermaid-cli for the diagrams, `node portfolio/presentation/build_presentation.js`.
   Tests check that the report and the diagrams stay in sync.
6. **Dependencies:** keep `requirements*.txt` in sync with `pyproject.toml` (a test enforces it), run
   `pip-audit -r requirements.txt`, and regenerate the inventory with `scripts/generate_dependency_inventory.py`.
7. **Release:** bump `pyproject.toml` and `src/transmutiq/__init__.py`, add a CHANGELOG entry, wait for green CI, then tag
   `vX.Y.Z` on that commit and publish a GitHub release.
