# TransmutIQ — Build Status

Permanent progress tracker. Update at the end of every stage (and whenever a
stage's state changes). Read together with [PROJECT_BRIEF.md](PROJECT_BRIEF.md).

| Stage | Title | Status |
|---|---|---|
| 0 | Project initialization and foundation | ✅ COMPLETE (2026-11-30) |
| 1 | Complete synthetic German company data generation and ground truth | ✅ COMPLETE (2026-11-30) |
| 2 | Bronze/Silver/Gold data platform with DuckDB and SQL | ✅ COMPLETE (2026-11-30) |
| 3 | LLM-powered process discovery using Groq and pm4py | ⚪ NOT STARTED |
| 4 | Automation opportunity scoring, ROI and Power BI-ready exports | ⚪ NOT STARTED |
| 5 | Invoice document intelligence (XRechnung, ZUGFeRD, PDF, scans) | ⚪ NOT STARTED |
| 6 | Intelligent AP exception agent | ⚪ NOT STARTED |
| 7 | German/English invoice-status chatbot | ⚪ NOT STARTED |
| 8 | Before/after simulation and Streamlit dashboard | ⚪ NOT STARTED |
| 9 | Integration, QA, documentation and portfolio delivery | ⚪ NOT STARTED |

---

## Stage 0 — Project initialization and foundation

**Status:** ✅ COMPLETE (started and completed 2026-11-30)

**Objectives.** Project structure, permanent documentation, Python environment,
Groq LLM abstraction with mock mode, initial synthetic data generator with
planted errors and separate ground truth, tests, Git history pushed to GitHub.

**Completed work.**
- Environment inspected (cloud container, Python 3.13.18, Git 2.43.0,
  `GROQ_API_KEY` present in the environment — value never printed).
- Repository verified empty (no commits, no branches) before any change.
- Project structure, `pyproject.toml`, `requirements.txt`, `.env.example`, `.gitignore`.
- `transmutiq.config` (settings, logging) and `transmutiq.integrations.llm_provider`.
- `transmutiq.data_generation` (models, generator, validation) and Stage 0 dataset.
- Documentation: PROJECT_BRIEF, DECISIONS, README, architecture, methodology, stage prompts.

**Pending work.** None for Stage 0.

**Test results (executed 2026-11-30, cloud container, Python 3.13.18).**
- `pytest` (no key, mock mode): 108 passed, 1 skipped (opt-in live Groq test).
- `RUN_LIVE_LLM_TESTS=1 pytest`: 109 passed (live structured extraction via `openai/gpt-oss-120b`).
- Fresh clone + new venv + `pip install -e ".[dev]"` + `pytest` without `GROQ_API_KEY`: 108 passed, 1 skipped.
- Coverage (`pytest --cov=transmutiq`): 90% of statements.
- `python -m compileall src scripts tests`: OK.
- `python scripts/check_secrets.py`: no secrets found; `.env` ignored.
- `python scripts/check_environment.py --live`: Groq reachable, model `openai/gpt-oss-120b` replied.
- Generator (seed 42): 10 suppliers, 18 POs, 18 goods receipts, 22 invoices,
  137 process events, 10 ground-truth labels (2 per error type); integrity and
  ground-truth checks pass; re-running produces byte-identical files.

**Known issues.**
- The first push attempt returned HTTP 403 (Claude GitHub App lacked repository
  access). Resolved after the owner granted access; push succeeded on 2026-11-30.
- Stage 0 data is intentionally small (see docs/methodology/SYNTHETIC_DATA_STAGE0.md).

**Git.** Pushed to `origin/main` (https://github.com/munshineel/TransmutIQ).
Stage 0 commits, verified identical on GitHub before this status update:
`c801f95` chore: initialize TransmutIQ project structure ·
`b03f6b0` feat: add Groq provider and project configuration ·
`56460aa` feat: add initial synthetic data generator ·
`fe2efad` docs: add project architecture and development roadmap ·
`84ae743` test: add secret scan and repository hygiene checks ·
`8cc15b1` docs: record Stage 0 test results in build status.
This status update is the commit that follows `8cc15b1`.

**Next action.** Stage 1 — complete synthetic German company data generation.
Resume: read PROJECT_BRIEF.md and this file, then save the detailed Stage 1
prompt to docs/claude_prompts/STAGE_1.md and build on src/transmutiq/data_generation/.

---

## Stage 1 — Complete synthetic German company data generation and ground truth

**Status:** ✅ COMPLETE (started and completed 2026-11-30)

**Objectives.** Full-scale, reproducible synthetic AP history for the fictional
NordWerk GmbH with 16 planted error categories, separate ground truth, a data
quality report, CSV/Parquet export, a configurable CLI and tests.
Prompt: [docs/claude_prompts/STAGE_1.md](docs/claude_prompts/STAGE_1.md).

**Completed work.**
- Package `src/transmutiq/data_generation/stage1/`: `models.py` (Pydantic
  models), `config.py` (`GenerationConfig`, small profile, error rates),
  `reference.py`, `identifiers.py` (IBAN / VAT-ID / BIC), `specs.py`,
  `generator.py` (generation, planting, as-is AP simulation), `communications.py`
  (DE/EN templates), `quality.py` (oracle and quality report), `export.py`
  (CSV/Parquet, manifests, loaders with ground-truth guard), `documents.py`
  (sample invoices), `cli.py`.
- `scripts/generate_synthetic_data.py`; console script `transmutiq-generate-stage1`.
- Generated dataset committed: `data/raw/<table>/` (CSV + Parquet,
  `manifest.json`), `data/ground_truth/` (labels, communication links,
  generation metadata, quality report), `data/invoices/stage1_samples/`.
  Stage 0 data in `data/raw/stage0` and `data/ground_truth/stage0` unchanged.
- Docs: `docs/methodology/SYNTHETIC_DATA_METHODOLOGY.md`,
  `docs/architecture/STAGE_1_DATA_MODEL.md`, ADR-013 to ADR-018, README.
- Dependency added: `pyarrow>=17,<24` (tested 23.0.1). Stage 0 change: two
  supplier categories (office supplies, catering) added to `SupplierCategory`.

**Dataset (seed 42, 2025-01-01 to 2026-06-30, snapshot 2026-06-30).**

| Entity | Records | Minimum |
|---|---:|---:|
| Suppliers / supplier master records | 120 / 120 | 100 / 100 |
| Employees / departments | 30 / 5 | 25 / 5 |
| Purchase orders (+ 585 lines) | 320 | 200 |
| Goods receipts (+ 713 lines) | 360 | 200 |
| Invoices (+ 1,308 lines) | 720 | 500 |
| Approvals | 567 | 200 |
| Payments (simulated) | 700 | 200 |
| E-mails / support tickets | 675 / 160 | 200 / 100 |
| Process events (52 variants) | 7,584 | 2,000 |
| Ground-truth records (all 16 categories) | 283 (176 planted, 107 emergent) | — |
| Communication links (ground truth) | 835 | — |

Labels by category: delayed_approval 24, duplicate_invoice 14,
duplicate_payment_reference 7, goods_receipt_discrepancy 11,
inconsistent_supplier_information 15, incorrect_invoice_reference 9,
incorrect_line_item_totals 10, incorrect_vat_amount 12, incorrect_vat_rate 12,
invalid_iban 8, invoice_po_amount_mismatch 15, missing_goods_receipt 9,
missing_purchase_order 11, missing_supplier_master_data 6, overdue_invoice 31,
rework_loop 89.

**Quality report (seed 42).** PASS: 0 generator defects, 0 duplicate keys,
0 unexpected integrity or financial findings (all broken references and wrong
amounts are explained by labels), 0 invalid dates, 0 oracle disagreements,
0 leakage findings, all minimums met. Also PASS with 0 defects for seeds 1, 7
and 2026 (small profile), custom sizes, and a 2,500-invoice run.

**Reproducibility.** Regenerating with the same configuration gives identical
records (tested); the committed dataset equals the generator output (tested,
on Python 3.13 and 3.11); two CLI runs produced byte-identical CSV and JSON
files apart from `run_metadata.json`; a different seed gives different data.
Parquet is written and round-trips (logically identical; bytes depend on the
pyarrow version, so not hashed).

**Test results (executed 2026-11-30, cloud container).**
- Python 3.13.18: `pytest` → 191 passed, 1 skipped (opt-in live Groq test).
- Python 3.11.18 (fresh venv, `pip install -e ".[dev]"`): 191 passed, 1 skipped.
- Stage 1 test files alone (`tests/test_stage1_*.py`): 79 tests, all passed.
- `python -m compileall -q src scripts tests`: OK.
- `python scripts/check_secrets.py`: no secrets found; `.env` ignored.

**Known issues / limitations.**
- Data is synthetic; distributions are design choices, not real-company estimates.
- Sample UBL files are simplified, not validated against the XRechnung schematron;
  real PDF/ZUGFeRD files and scanned images are Stage 5 work.
- The e-mail count (675) exceeds the configured base (420) because supplier
  queries produce replies; this is intended.
- The seed-42 dataset contains no CHF invoices (the generator supports them).

**Git.** Pushed to `origin/main` (https://github.com/munshineel/TransmutIQ) and
verified with `git fetch` (local HEAD = `origin/main` = `1fa45c1`):
`50421cb` docs: save the full Stage 1 prompt ·
`94a0a87` feat(stage1): add validated data models, configuration and identifier helpers ·
`1a3cd20` feat(stage1): generate the NordWerk AP dataset with planted errors and ground truth ·
`acc0677` feat(stage1): add CSV/Parquet export, sample invoice documents and CLI ·
`3ee227d` test(stage1): cover models, counts, integrity, ground truth, quality, export and CLI ·
`78f559f` data: add the generated Stage 1 dataset (seed 42) ·
`1fa45c1` docs: document Stage 1 methodology, data model and decisions.
This status update is the commit that follows `1fa45c1`.

**Post-completion fix (2026-11-30): Windows line endings.** The owner reported
`test_committed_dataset_matches_generator` failing on Windows (Python 3.11.3)
after `pip install -e ".[dev]"`. Root cause: Git's Windows default
`core.autocrlf=true` converted the committed CSVs to CRLF, including line
breaks inside quoted e-mail bodies, so all 675 `emails.body` values loaded
with `\r\n` (no other table or field differed; dependency versions, pandas,
pyarrow, timestamps and hash seeds were ruled out). Reproduced in an
`autocrlf=true` checkout. Fix (ADR-019): `.gitattributes` (`data/** -text`),
CRLF normalisation inside CSV fields on load, and 4 regression tests. Dataset
and seed unchanged. Results after the fix: Python 3.13.18 and 3.11.18 →
195 passed, 1 skipped; simulated Windows (`autocrlf=true`) fresh clone →
195 passed, 1 skipped; an existing CRLF checkout passes the dataset test right
after `git pull` and needs `git rm -r -q --cached data && git checkout HEAD -- data`
once to restore byte-exact files (the hash test says so).

**Next action.** Stage 2 — Bronze/Silver/Gold data platform with DuckDB and SQL,
after the owner reviews Stage 1 and sends the Stage 2 prompt. Resume: read
PROJECT_BRIEF.md and this file, then docs/claude_prompts/STAGE_2.md; ingest from
`data/raw/` only (never `data/ground_truth/`).

## Stage 2 — Bronze/Silver/Gold data platform with DuckDB and SQL

**Status:** ✅ COMPLETE (started and completed 2026-11-30). Prompt:
`docs/claude_prompts/STAGE_2.md`. Starting commit: `7f6b4e1` (Stage 1 + Windows fix).

**Objectives.** Medallion warehouse over the Stage 1 operational data, Gold in
SQL, data quality framework, incremental pipeline, exports, Databricks preparation,
with the ground truth kept out of every layer.

**Completed work.**
- *Pipeline* `src/transmutiq/data_platform/` (database, ingestion, bronze, silver,
  gold, quality, exports, pipeline, cli, dictionary) and `scripts/run_data_pipeline.py`
  (`--full-refresh`, `--skip-exports`, `--validate-only`, `--output-dir`, `--db-path`,
  `--raw-dir`, `--source-format csv|parquet`, `--approval-sla-days`, `--price-tolerance`,
  `--log-level`; also `transmutiq-pipeline`). Steps: discover_sources, ingest_bronze,
  validate_bronze, transform_silver, check_silver, transform_gold, check_gold, export_gold.
- *DuckDB* `data/transmutiq.duckdb` (configurable, `DUCKDB_PATH`), schemas bronze,
  silver, gold, metadata (ingestion_log, bronze_reconciliation, data_quality_results,
  pipeline_runs, pipeline_steps).
- *Bronze* 16 tables, all-VARCHAR CSV landing (Parquet keeps types), 6 lineage
  columns, SHA-256, manifest schema and count contract, replace semantics, incremental
  skip of unchanged files, reconciliation (ADR-020, ADR-021, ADR-026).
- *Silver* 9 SQL files (`sql/silver/`): 16 standardised tables + `invoice_validation`
  (one row per invoice, ~33 flags); IBAN mod-97, VAT ID format + German check digit,
  invoice-number keys, CRLF→LF; anomalies flagged, never corrected (ADR-022).
- *Gold* 10 SQL files (`sql/gold/`), 22 datasets with parsed metadata headers (ADR-023):
  dim_date, dim_supplier, dim_employee, fact_invoice, invoice_processing_times,
  processing_time_summary, supplier_performance, supplier_monthly_activity,
  approval_performance, approval_summary, invoice_exceptions, exception_summary,
  exception_monthly, activity_statistics, activity_monthly, activity_department,
  automation_activity_inputs, automation_process_inputs, supplier_workload,
  monthly_finance, monthly_payments, ap_kpis.
- *Quality*: technical defects (blocking if high/critical) vs business anomalies
  (reported); JSON + Markdown report, also written when a run fails.
- *Exports*: CSV (LF), Parquet, Power BI CSV with friendly names + `powerbi_model.json`,
  `export_manifest.json`; every file read back and compared with Gold. Not committed (ADR-025).
- *Ground truth*: protection via `config/data_access.py` (ADR-024); never read.
- *Docs*: `docs/architecture/STAGE_2_DATA_PLATFORM.md`,
  `docs/methodology/DATA_QUALITY_METHODOLOGY.md`, generated
  `docs/methodology/DATA_DICTIONARY.md` (`scripts/generate_data_dictionary.py`),
  `sql/databricks/` (4 SQL files + README, **prepared, not tested on Databricks**,
  PySpark approach documented only), `sql/bronze/README.md`, ADR-020 to ADR-029.
- *Dependencies*: only the DuckDB floor changed, `>=1.1` → `>=1.3,<3` (ADR-027).

**Reference build (executed 2026-11-30, committed seed-42 data, CSV source,
`--full-refresh`, about 4 s).** Bronze 16 tables / 13,968 rows; Silver 17 / 14,688;
Gold 22 / 4,648 (fact_invoice 720, invoice_processing_times 720, approval_performance 567,
dim_date 589, dim_supplier 120, supplier_workload 120, supplier_performance 98,
supplier_monthly_activity 454, invoice_exceptions 384, activity_monthly 303,
exception_monthly 262, ap_kpis 79, exception_summary 42, activity_department 34,
dim_employee 30, monthly_finance 27, monthly_payments 26, activity_statistics 20,
automation_activity_inputs 20, automation_process_inputs 18, processing_time_summary 8,
approval_summary 7). A Parquet-sourced run gives identical Silver and Gold.
Quality: **PASS**, 243 checks (Bronze 48, Silver 161 technical + 69 business, Gold 34),
0 technical failures; 42 business checks flag 1,439 records, e.g. duplicate candidates 14,
VAT amount mismatch 12, unexpected VAT rate 12, missing PO 11, PO not found 5, price
variance 8, goods receipt missing 9, quantity above accepted 11, invoice IBAN invalid 6,
payment IBAN differs from master 34, duplicate payment references 7, approval SLA
breached 24, PO overbilled 33, rework cases 89. Key KPIs: 720 invoices, EUR 8,048,863.64
and GBP 44,624.84 gross; 681 paid; 27 open (EUR 281,713.77); 31 overdue; on-time
payment rate 0.9633; 210 invoices with exceptions (0.2917). These are results on
synthetic data. Precision/recall against the ground truth is not measured in Stage 2.

**Test results (executed 2026-11-30, cloud container).**
- Python 3.13.18 (DuckDB 2.0.1): `pytest` → 289 passed, 1 skipped (opt-in live Groq test).
- Python 3.11.18 (DuckDB 2.0.1): 289 passed, 1 skipped.
- Stage 2 tests (`tests/test_stage2_*.py`, 94 tests) also pass on Python 3.11 with DuckDB 1.3.2.
- All 195 Stage 0/1 tests unchanged and passing; no test weakened.
- `python -m compileall -q src scripts tests`: OK. `python scripts/check_secrets.py`: no secrets.

**Known issues / limitations.**
- Bronze keeps only the latest snapshot per dataset (history in the ingestion log).
- Silver/Gold rebuilds are whole-layer (seconds at this size).
- Expected VAT rate is a simplified rule; VAT IDs are not checked against VIES (ADR-028).
- Business checks find candidates; their accuracy is evaluated in a later stage.
- Databricks SQL is untested; only `fact_invoice` is translated.
- On a Windows checkout made before ADR-019, Bronze reports a non-blocking
  `manifest_checksum` finding until the data files are restored once (see Stage 1 fix).

**Git.** Pushed to `origin/main`: `b26a1c7` docs: save the full Stage 2 prompt ·
`1a37130` feat: add DuckDB data platform foundation · `710ea60` feat: implement Bronze
ingestion · `f41e715` feat: implement Silver standardization and quality checks ·
`9d9b67e` feat: add SQL-based Gold analytical warehouse · `5c09673` feat: implement
pipeline orchestration and exports · `4184623` refactor: route label-directory
protection through config · `8e1959a` test: add Medallion pipeline integration tests ·
`89226a9` feat: generate the Stage 2 data dictionary from the warehouse · `8e93c09` docs:
document Stage 2 architecture, data quality and Databricks prep. This status update is
the commit that follows `8e93c09`.

**Next action.** Stage 3 — LLM-powered process discovery (Groq + pm4py), after the
owner reviews Stage 2 and sends the Stage 3 prompt. Resume: read PROJECT_BRIEF.md and
this file, run `python scripts/run_data_pipeline.py --full-refresh`, and build on
`gold.*` and `silver.process_events`; never read `data/ground_truth/` outside a
controlled evaluation.

## Stage 3 — LLM-powered process discovery using Groq and pm4py

**Status:** ⚪ NOT STARTED
**Objectives.** LLM-assisted event extraction (Pydantic-validated); pm4py
discovery of maps, variants, frequencies, waiting times, bottlenecks, rework,
deviations and approval delays.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** Await the owner's Stage 3 prompt; input is the Stage 2 warehouse.

## Stage 4 — Automation opportunity scoring, ROI and Power BI-ready exports

**Status:** ⚪ NOT STARTED
**Objectives.** Scoring engine, ROI/payback with documented assumptions,
ranked backlog, Power BI-ready exports and dashboard specs.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 3.

## Stage 5 — Invoice document intelligence

**Status:** ⚪ NOT STARTED
**Objectives.** Format detection and field extraction for XRechnung,
ZUGFeRD/Factur-X, PDF and scanned invoices.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 4.

## Stage 6 — Intelligent AP exception agent

**Status:** ⚪ NOT STARTED
**Objectives.** Deterministic financial controls, matching, risk score,
simulated decisions, German e-mail drafts, escalation, audit trail.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 5.

## Stage 7 — German/English invoice-status chatbot

**Status:** ⚪ NOT STARTED
**Objectives.** Bilingual chatbot over parameterized read-only queries.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 6.

## Stage 8 — Before/after simulation and Streamlit dashboard

**Status:** ⚪ NOT STARTED
**Objectives.** Baseline vs assisted simulation on the same workload, measured
against ground truth; integrated Streamlit dashboard.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 7.

## Stage 9 — Integration, QA, documentation and portfolio delivery

**Status:** ⚪ NOT STARTED
**Objectives.** End-to-end integration, QA, screenshots, demo, portfolio delivery.
**Completed work.** —  **Pending work.** All.  **Test results.** —
**Known issues.** —  **Next action.** After Stage 8.

---

## How to resume

1. Read `PROJECT_BRIEF.md` (vision, rules, full spec) and this file.
2. Open `docs/claude_prompts/STAGE_<n>.md` for the stage being worked on.
3. Set up the environment (see README → Installation) and run `pytest`.
4. Continue with the first stage that is not ✅ COMPLETE.
