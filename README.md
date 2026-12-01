# TransmutIQ

**AI-assisted accounts-payable transformation: discover, prioritise, automate and measure.**

[![tests](https://github.com/munshineel/TransmutIQ/actions/workflows/tests.yml/badge.svg)](https://github.com/munshineel/TransmutIQ/actions/workflows/tests.yml)
[![security](https://github.com/munshineel/TransmutIQ/actions/workflows/security.yml/badge.svg)](https://github.com/munshineel/TransmutIQ/actions/workflows/security.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.13-blue) ![License](https://img.shields.io/badge/license-MIT%20%28deps%3A%20see%20audit%29-green) ![Version](https://img.shields.io/badge/version-1.0.1-informational)

### ▶ Live demo: **[transmutiq.streamlit.app](https://transmutiq.streamlit.app)**

[![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://transmutiq.streamlit.app)
Hosted on Streamlit Community Cloud (free tier) with the same offline demo data: synthetic data, a deterministic
mock LLM, no Groq calls. The first visit after the app has been idle can take 1–3 minutes while the server wakes up
and builds the demo warehouse. Reviews and saved runs on the shared demo are temporary and visible to other
visitors; they are reset whenever the server restarts.

**New here?** Start with the [Final Handover Guide](docs/FINAL_HANDOVER_GUIDE.md) or the
[Windows Installation Guide](docs/guides/WINDOWS_INSTALLATION.md). Releases: [v1.0.0](https://github.com/munshineel/TransmutIQ/releases/tag/v1.0.0)
(Stage 9); 1.0.1 = Stage 10 (status in the [release checklist](docs/FINAL_RELEASE_CHECKLIST.md)).

TransmutIQ takes the accounts-payable (AP) department of a mid-sized German manufacturer through the four steps
of a finance transformation, and implements each one as working software:

1. **Discover** how invoices really flow (LLM-assisted event extraction + pm4py process mining).
2. **Prioritise** what to automate (measured metrics, weighted scoring, ROI and payback).
3. **Automate** invoice reading and checking (XRechnung / ZUGFeRD / PDF extraction, an explainable exception
   agent with human review and an audit trail, a German/English status chatbot).
4. **Measure** the effect (a reproducible before/after simulation).

Everything runs **offline** on a laptop: an eight-page Streamlit app on a DuckDB warehouse, with a deterministic
mock instead of the optional Groq LLM.

> **Synthetic data disclosure.** NordWerk GmbH is a **fictional** company. All suppliers, people, IBANs, invoices
> and events are **synthetic** (seed 42). Agent decisions are **simulated**: nothing is approved, paid or sent.
> Financial figures are **estimates** under documented assumptions. TransmutIQ is a portfolio project, not
> certified tax, accounting or e-invoicing software, and it has not been deployed for any company.

![Executive Overview](docs/screenshots/01_executive_overview.png)

## Contents

[Business problem](#business-problem) · [Features](#main-features) · [Architecture](#system-architecture) ·
[Stack](#technology-stack) · [Screenshots](#application-screenshots) · [Components](#components) ·
[Business impact](#business-impact) · [Install](#installation) · [Demo](#demo-mode) · [Tests](#testing) ·
[Databricks](#databricks-readiness) · [Power BI](#power-bi-integration) · [Limitations](#known-limitations) ·
[Roadmap](#future-roadmap) · [Documentation](#documentation-map)

## Business problem

AP teams in German mid-sized companies still register, look up, match and check invoices by hand. They answer
"where is my invoice?" calls and chase suppliers by e-mail. Duplicate payments and changed bank details are costly
risks. From **1 January 2027** (previous-year turnover above EUR 800,000) and **2028** (everyone), domestic B2B
invoices must be structured e-invoices (§ 14, § 27 (38) UStG; see the
[German e-invoicing guide](docs/GERMAN_E_INVOICING_GUIDE.md)). TransmutIQ shows how to find out where AP time goes,
which automation pays off, and how to automate checks **without removing human control**.

## Main features

| Area | What it does |
|---|---|
| Synthetic data | Seeded generator: 120 suppliers, 720 invoices, POs, goods receipts, payments, approvals, e-mails, tickets, 7,584 process events and sample documents. 283 planted errors and effects are kept as separate evaluation labels |
| Data platform | DuckDB Bronze (16) → Silver (17) → Gold (60 SQL tables); manifest reconciliation, data-quality checks, CSV/Parquet/Power BI exports |
| Process discovery | Event extraction from e-mails and tickets (Groq or a deterministic mock, Pydantic-validated); pm4py DFG, Inductive Miner, Petri net, variants, waiting times, bottlenecks, rework, deviations |
| Prioritisation | 8 automation opportunities scored on measured volumes and effort; ROI, payback, scenarios, sensitivity; capacity and cash kept apart |
| Document intelligence | Content-based detection of XRechnung (UBL/CII), ZUGFeRD/Factur-X, digital PDF and scans; field provenance and confidence; Decimal validation; XSD checks; optional Tesseract OCR |
| Exception agent | 66 rules: supplier and IBAN verification, VAT, duplicates, PO / goods-receipt / three-way matching; explainable risk score; `APPROVE_SIMULATED` · `FLAG_FOR_REVIEW` · `REJECT_SIMULATED` · `ESCALATE_TO_HUMAN` |
| Human review & audit | Review queue, override reasons, append-only history, hash-chained audit log, German supplier e-mail drafts (never sent) |
| Chatbot | German/English invoice and supplier questions answered only by 27 parameterised, read-only SQL templates; optional validated LLM rewording |
| Business impact | Before/after simulation; metrics tagged measured / derived / estimated; reproducible, append-only runs |
| Application | 8 Streamlit pages with real interactions; offline by default |

## System architecture

```mermaid
flowchart LR
  RAW[("Synthetic sources<br/>data/raw · data/invoices")] --> BR["Bronze"] --> SI["Silver"] --> GO["Gold<br/>(SQL)"]
  GT[("data/ground_truth<br/>evaluation only")] --> EV["Agent evaluation"]
  GO --> DISC["Process discovery<br/>pm4py"] --> PRIO["Prioritisation<br/>ROI"]
  RAW --> DI["Document intelligence"] --> AG["Exception agent"] --> HR["Human review<br/>+ audit"]
  GO --> AG & CB["DE/EN chatbot"] & SIM["Before/after simulation"]
  LLM["Groq (optional) /<br/>deterministic mock"] -. advisory .-> DISC & DI & AG & CB
  DISC & PRIO & DI & AG & HR & CB & SIM --> APP["Streamlit app<br/>8 pages"]
  GO & AG & SIM --> PBI["Power BI package"]
  AG --> EV
```

Full architecture (system, data, AI, invoice journey, deployment, navigation), with Mermaid sources and SVG/PNG
exports: **[docs/architecture/SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md)**.

## Technology stack

| Layer | Technologies |
|---|---|
| Language & packaging | Python 3.11 / 3.13, setuptools (`pyproject.toml`), console scripts |
| Data | DuckDB (≥ 1.3), SQL, pandas, PyArrow / Parquet |
| AI | Groq API (optional, `openai/gpt-oss-120b`), deterministic mock provider, Pydantic / pydantic-settings |
| Process mining | pm4py (AGPL-3.0), Graphviz *(optional)*, matplotlib |
| Documents | lxml, pdfplumber, pypdf, pypdfium2, factur-x, Pillow, Tesseract *(optional program)* |
| Application | Streamlit, Plotly |
| Quality & delivery | pytest, ruff, pip-audit, GitHub Actions, Mermaid |
| Optional / prepared | Power BI (file package), Databricks (SQL scripts + PySpark example, untested) |

## Application screenshots

| | |
|---|---|
| ![Process discovery](docs/screenshots/03_directly_follows_graph.png) Directly-follows graph (pm4py) | ![ROI](docs/screenshots/05_roi_comparison.png) Automation ROI comparison |
| ![Extraction](docs/screenshots/07_invoice_extraction_results.png) XRechnung extraction with provenance | ![Agent](docs/screenshots/08_exception_agent.png) Exception agent decisions |
| ![Draft](docs/screenshots/10_german_supplier_email_draft.png) German supplier e-mail draft (not sent) | ![Chatbot](docs/screenshots/11_invoice_chatbot.png) German/English chatbot |
| ![Impact](docs/screenshots/12_business_impact.png) Before/after business impact | ![Data platform](docs/screenshots/14_data_platform.png) Data platform |

All 15 screenshots with descriptions: **[docs/SCREENSHOT_GALLERY.md](docs/SCREENSHOT_GALLERY.md)**.

## Components

**Data engineering.** `src/transmutiq/data_platform`, `sql/silver`, `sql/gold`. Bronze lands the 16
operational tables as strings with lineage and SHA-256 reconciliation. Silver types and standardises them and
flags anomalies without correcting them. Gold is built in SQL only (star schema around `fact_invoice`, KPIs,
exceptions, approvals). Quality results go to `metadata.data_quality_results`.
→ [Stage 2 architecture](docs/architecture/STAGE_2_DATA_PLATFORM.md) ·
[data quality](docs/methodology/DATA_QUALITY_METHODOLOGY.md) · [data dictionary](docs/methodology/DATA_DICTIONARY.md)

**Process discovery.** `src/transmutiq/discovery`. 7,584 recorded events plus 127 accepted events extracted
from e-mails and tickets give 7,711 events, 720 cases, 27 activities and 84 variants. Timestamps are never invented.
→ [Stage 3](docs/architecture/STAGE_3_PROCESS_DISCOVERY.md) ·
[methodology](docs/methodology/PROCESS_DISCOVERY_METHODOLOGY.md)

**Automation prioritisation.** `src/transmutiq/prioritization`. A measured metric library, validated
assumptions, effort pools, weighted scores (purchase-order matching ranks first at 72.4), and ROI / payback /
scenarios. → [methodology](docs/methodology/AUTOMATION_SCORING_METHODOLOGY.md) · [business case](docs/business_case.md)

**Document intelligence.** `src/transmutiq/document_intelligence`. Hardened XML parsing, XSD validation,
PDF text and embedded-XML extraction, optional OCR, and provenance and confidence per field. Never approves anything.
→ [Stage 5](docs/architecture/STAGE_5_DOCUMENT_INTELLIGENCE.md) ·
[methodology](docs/methodology/INVOICE_EXTRACTION_METHODOLOGY.md)

**Exception agent.** `src/transmutiq/agents`. Deterministic rules and a capped risk score with a fixed decision
precedence. A changed IBAN always escalates. An LLM narrative may be added after the decision, but it can never
influence the decision. Separate evaluation against the labels (`scripts/evaluate_exception_agent.py`): precision
0.99, recall 1.0 on synthetic data. → [Stage 6](docs/architecture/STAGE_6_EXCEPTION_AGENT.md) ·
[methodology](docs/methodology/EXCEPTION_DETECTION_METHODOLOGY.md)

**Chatbot.** `src/transmutiq/chatbot`. Rule-based language and intent detection (12 intents), entity
extraction, and whitelisted, parameterised read-only query templates. The LLM is optional and may only reword
(validated). → [Stage 7](docs/architecture/STAGE_7_CHATBOT.md) · [methodology](docs/methodology/CHATBOT_QUERY_METHODOLOGY.md)

**Application.** `src/transmutiq/app`. Executive Overview, Process Discovery, Automation Opportunities,
Invoice Intelligence, AI Exception Agent, Invoice Chatbot, Business Impact, Data Platform.
→ [Stage 8](docs/architecture/STAGE_8_BUSINESS_APPLICATION.md)

## Business impact

Simulation on the 720-invoice synthetic workload (default assumptions, metrics signature `09cad5ac50dfd810`):

| Metric | Baseline | Assisted | Basis |
|---|---|---|---|
| Automation rate | 0.3 % | 29.2 % | measured → derived |
| Human intervention | 99.7 % | 70.8 % | measured → derived |
| Handling time per invoice | 27.7 min | 9.2 min | estimated |
| Cycle time receipt → posting | 150.9 h | 72.6 h | measured → estimated |
| Duplicates paid / detected | 6 paid | 15 detected | measured |
| Net annual benefit · first-year ROI | — | −EUR 17,116 · −114.5 % | estimated |

At 40 invoices per month the estimated business case is **negative**. Payback within 36 months would need about
707 invoices per month. The report keeps capacity, realizable savings and cost avoidance apart:
**[docs/BUSINESS_IMPACT_REPORT.md](docs/BUSINESS_IMPACT_REPORT.md)**.

## Installation

Requirements: **Python 3.11 or newer** (3.11 and 3.13 tested) and Git. Optional system tools: Graphviz (process
map images) and Tesseract with German data (OCR for scans). Both are optional.

### Windows (PowerShell), one command

```powershell
git clone https://github.com/munshineel/TransmutIQ.git
cd TransmutIQ
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

This creates `.venv`, installs TransmutIQ with its dev tools, creates `.env` from `.env.example` (no key needed),
builds the offline demo warehouse and reports whether Graphviz and Tesseract are available. It is **safe to
re-run**: an existing `.env` and warehouse are kept (`-RebuildDemo` forces a rebuild after a backup). This script is
executed on a Windows runner in CI. Details and recovery: [docs/guides/WINDOWS_INSTALLATION.md](docs/guides/WINDOWS_INSTALLATION.md).

### Windows, manual

```powershell
git clone https://github.com/munshineel/TransmutIQ.git
cd TransmutIQ
py -3.11 -m venv .venv            # or py -3.13
.\.venv\Scripts\Activate.ps1      # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev]"           # alternatively: pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

### macOS / Linux

```bash
git clone https://github.com/munshineel/TransmutIQ.git && cd TransmutIQ
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

### Optional system tools

- **Graphviz**: Windows `winget install graphviz`; macOS `brew install graphviz`; Debian/Ubuntu
  `sudo apt install graphviz`. Without it, process maps are written as `.dot` sources.
- **Tesseract OCR** with German data: Windows, the UB Mannheim build (tick "German") or
  `winget install --id UB-Mannheim.TesseractOCR`; if it is not on `PATH`, set
  `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`. macOS `brew install tesseract tesseract-lang`;
  Debian/Ubuntu `sudo apt install tesseract-ocr tesseract-ocr-deu`. Without it, scans are reported as needing OCR.
  Check with `python scripts/process_invoice_documents.py --check-ocr`.

## Environment configuration

`.env` (copied from `.env.example`, git-ignored):

| Variable | Default | Meaning |
|---|---|---|
| `LLM_MODE` | `auto` | `auto` = Groq if `GROQ_API_KEY` is set, otherwise the mock; `mock` = always offline; `groq` = require Groq |
| `GROQ_API_KEY` | empty | Optional. Never committed, logged or displayed |
| `GROQ_MODEL` / `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-120b` / `openai/gpt-oss-20b` | Groq models |
| `DUCKDB_PATH` | `data/transmutiq.duckdb` | Warehouse file |
| `RANDOM_SEED` | `42` | Synthetic data seed |

`python scripts/check_environment.py` prints versions and settings without secrets; `--live` makes one tiny Groq call.

## Demo mode

One command rebuilds everything from the synthetic data, **offline and deterministically**. It needs no Groq key,
Databricks, Power BI or existing database:

```bash
python scripts/run_demo.py --launch                    # rebuild (~1 min), then open http://localhost:8501
python scripts/run_demo.py --regenerate-data --launch  # also regenerate data/raw with seed 42 first
```

Windows: double-click **`scripts\run_demo.bat`**, or after setup simply run **`scripts\run_app.bat`**. It builds
the demo data automatically if the database is missing. To start the app manually:
`python -m streamlit run src\transmutiq\app\main.py`; stop it with **Ctrl+C**. A 5–7 minute walkthrough is in
[portfolio/DEMO_SCRIPT.md](portfolio/DEMO_SCRIPT.md).

The demo runs, in order: pipeline `--full-refresh` → discovery `--mock` → prioritisation → document processing
(no LLM) → exception agent → simulation → Power BI export. It forces `LLM_MODE=mock` and passes no credentials to
these steps. The data is labelled synthetic in the app. An existing warehouse is copied to `data/backups/` first, and
the build ends with `exports/reproducibility_manifest.json`; compare it with the
[reference build](docs/reproducibility/REFERENCE_BUILD.md) (metrics signature `09cad5ac50dfd810`). After the one-time
`pip install`, everything runs **without internet**; this was verified in a network-isolated run in Stage 10.

Individual stages (each with `--help`): `scripts/generate_synthetic_data.py`, `run_data_pipeline.py`,
`run_process_discovery.py`, `run_prioritization.py`, `process_invoice_documents.py`, `run_exception_agent.py`,
`evaluate_exception_agent.py`, `run_chatbot.py`, `run_simulation.py`, `export_powerbi.py`.

## Testing

```bash
python -m pytest -q                         # full suite, offline (Windows: scripts\run_tests.bat)
python -m ruff check src scripts tests app  # correctness lint
python scripts/check_secrets.py             # secret scan
RUN_LIVE_LLM_TESTS=1 python -m pytest -m live   # optional: real Groq call (needs GROQ_API_KEY)
```

Results of the final Stage 9 and Stage 10 runs (Python 3.11 and 3.13 on Linux; CI on Windows) are in
**[docs/QA_FINAL_RESULTS.md](docs/QA_FINAL_RESULTS.md)**. Optional browser end-to-end check of all pages and journeys:
`python scripts/verify_app_e2e.py` (Playwright; see its docstring). A full run takes about 4 minutes on Linux and 10–20
minutes on Windows.

## Databricks readiness

The tested implementation is **local DuckDB**. Databricks is **prepared, not deployed or executed**: Unity
Catalog schema scripts, a Bronze landing template, SQL UDFs for the Silver macros, `fact_invoice` in Databricks
SQL, and a PySpark orchestration example (`sql/databricks/`).
→ **[docs/guides/DATABRICKS_SETUP.md](docs/guides/DATABRICKS_SETUP.md)**

## Power BI integration

Optional. `python scripts/export_powerbi.py` (also run by the demo) writes CSV/Parquet datasets, a semantic model
with verified primary and foreign keys, DAX measures tagged actual/estimate, and a report-page specification
to `exports/powerbi/`. **No `.pbix` report exists; Streamlit is the working application.**
→ **[docs/guides/POWER_BI_GUIDE.md](docs/guides/POWER_BI_GUIDE.md)**

## Security

Secrets stay in `.env` (git-ignored, `SecretStr`); the LLM never writes SQL and can never override a control; the
app uses read-only connections; uploads are validated and parsed XXE-safe; IBANs are masked; evaluation labels
never reach operational code. → [SECURITY.md](SECURITY.md) · [docs/SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md)

## Known limitations

- **Synthetic data** with clean, planted errors: detection (precision 0.99 / recall 1.0) and accuracy are upper
  bounds. Real invoices would need rule tuning.
- **Not compliance software**: XSD validation only (no KoSIT Schematron), no invoice issuing, no inbound channel.
- **Local single-user app** without authentication; DuckDB allows one writer at a time.
- **Groq** was tested on bounded samples (free-tier rate limits). Full runs use the mock.
- **Power BI and Databricks** artefacts have not been verified in those tools.
- The business case is **negative** at the synthetic volume, and that is reported as such.
- Distributing a bundle that includes pm4py/cvxopt carries AGPL/GPL obligations ([licence audit](docs/DEPENDENCY_LICENSE_AUDIT.md)).

## Future roadmap

KoSIT validator (Schematron) and invoice issuing; a PEPPOL or e-mail inbound channel; SSO and role-based review;
a server database; a tested Databricks migration with parity checks; approval-routing automation (OPP-08);
evaluation on anonymised real invoices.

## Documentation map

| Topic | Document |
|---|---|
| Architecture | [SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md) · stage notes in [docs/architecture/](docs/architecture/) |
| Methodologies | [docs/methodology/](docs/methodology/) |
| Business impact | [BUSINESS_IMPACT_REPORT.md](docs/BUSINESS_IMPACT_REPORT.md) |
| QA and security | [QA_FINAL_RESULTS.md](docs/QA_FINAL_RESULTS.md) · [SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md) |
| Guides | [Databricks](docs/guides/DATABRICKS_SETUP.md) · [Power BI](docs/guides/POWER_BI_GUIDE.md) · [German e-invoicing](docs/GERMAN_E_INVOICING_GUIDE.md) |
| Portfolio | [Overview](portfolio/PROJECT_OVERVIEW.md) · [Case study](portfolio/TECHNICAL_CASE_STUDY.md) · [Interview prep](portfolio/TECHNICAL_INTERVIEW_PREPARATION.md) · [Presentation](portfolio/presentation/TransmutIQ_Technical_Presentation.pptx) · [Demo script](portfolio/DEMO_SCRIPT.md) |
| Project records | [PROJECT_BRIEF](PROJECT_BRIEF.md) · [BUILD_STATUS](BUILD_STATUS.md) · [DECISIONS](DECISIONS.md) · [CHANGELOG](CHANGELOG.md) · [FINAL_REPORT](FINAL_REPORT.md) |
| Handover | [Final Handover Guide](docs/FINAL_HANDOVER_GUIDE.md) · [Release checklist](docs/FINAL_RELEASE_CHECKLIST.md) · [Windows installation](docs/guides/WINDOWS_INSTALLATION.md) · [Reference build](docs/reproducibility/REFERENCE_BUILD.md) |
| Dependencies & licences | [DEPENDENCY_LICENSE_AUDIT.md](docs/DEPENDENCY_LICENSE_AUDIT.md) · tested versions in [constraints/](constraints/) |
| Contributing | [CONTRIBUTING.md](CONTRIBUTING.md) · [LICENSE](LICENSE) (MIT for project code; pm4py is AGPL-3.0 and cvxopt GPL-3.0, see the audit and ADR-079) |

## Repository layout

```
TransmutIQ/
├── src/transmutiq/   config · integrations (LLM) · data_generation · data_platform · discovery · prioritization
│                     document_intelligence · agents · evaluation · chatbot · simulation · app (Streamlit)
├── sql/              silver · gold · discovery · prioritization · document_intelligence · exception_agent · databricks
├── data/             raw (synthetic sources) · invoices (sample documents) · ground_truth (evaluation only)
├── scripts/          stage CLIs · run_demo.py · setup_windows.ps1 · run_app/run_demo/run_tests launchers
├── tests/            pytest suite (offline)
├── docs/             architecture · methodology · guides · screenshots · business_impact · claude_prompts
├── portfolio/        overview, case study, interview prep, demo script, presentation/
├── exports/          generated outputs (git-ignored)
└── .github/          workflows (tests, security) · issue and PR templates
```

Built in ten stages; the prompts for each stage are kept in [docs/claude_prompts/](docs/claude_prompts/).
