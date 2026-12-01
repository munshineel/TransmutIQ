# Stage 8 — TransmutIQ business application and impact simulation

> **TransmutIQ — Intelligent Accounts Payable Transformation Platform.** A local, offline Streamlit application
> that brings Stages 0–7 together for the fictional NordWerk GmbH (synthetic data) and adds the before/after
> business-impact simulation. Agent decisions are simulated; nothing is paid, approved for real or sent.

## 1. Architecture

```
streamlit run src/transmutiq/app/main.py      (also: app/streamlit_app.py, scripts\run_app.bat, scripts/run_app.sh)
        │
        ▼
transmutiq.app.navigation ── st.navigation: 8 pages in 4 sections, logo, company identity, system status
        │
        ▼
transmutiq.app.views.<page>.render(ctx)        page layout only (KPI cards, Plotly charts, tables, forms)
        │
        ▼
transmutiq.app.services                         thin service layer, no business rules of its own
  data_service        constant read-only SQL (QUERIES), approved-schema previews/downloads, table inventory
  discovery_service   filters the Stage 3 event log and runs transmutiq.discovery.mining.discover (pm4py)
  document_service    Stage 5 DocumentProcessor on uploaded bytes (validated, in memory)
  agent_service       Stage 6 run_agent (one invoice, append) and human_review.apply_review
  simulation_service  Stage 8 transmutiq.simulation (inputs, compute, save, list)
  export_service      Power BI datasets, semantic model, DAX, dashboard spec
        │
        ▼
DuckDB warehouse (data/transmutiq.duckdb): bronze · silver · gold · metadata · discovery · prioritization ·
document_intelligence · exception_agent · simulation
```

Supporting modules: `theme.py` (colours, CSS, Plotly template), `state.py` (settings, warehouse handle, query
cache keyed by database modification time), `components/layout.py` (header, KPI cards, basis badges, tables),
`components/charts.py` (Plotly builders that return nothing for empty data), `components/chat.py` (Stage 7 chat UI,
moved from `app/components/`; a compatibility import remains there). Page modules live in `views/` (not `pages/`) so
Streamlit's automatic multipage discovery cannot interfere with `st.navigation`.

Configuration: existing `Settings` (`.env` / environment, e.g. `DUCKDB_PATH`, `GROQ_API_KEY`) and
`.streamlit/config.toml` (theme, `gatherUsageStats = false`, 20 MB upload limit). No second configuration system.

## 2. Pages

| # | Page | Integrates | Interactions |
|---|---|---|---|
| 1 | Executive Overview | Stage 2 Gold, Stage 3, Stage 6, Stage 8 | KPI cards (measured / estimate / derived / simulated), management summary generated from the metrics, 6 charts (trend, status, monthly value per currency, agent route per month, exception categories, departments) |
| 2 | Process Discovery | Stage 3 | filters by case start date, supplier and activity → pm4py re-discovery; DFG (frequency / median hours, edge threshold); pm4py model renderings; variants explorer; activity and department charts; waiting-time distributions; bottleneck ranking; rework loops; deviations; case explorer with event timeline |
| 3 | Automation Opportunities | Stage 4 | ranked backlog, scoring-dimension breakdown, financial comparison, scenarios, evidence quality, assumptions, opportunity detail — values read, never recalculated |
| 4 | Invoice Intelligence | Stage 5 | upload (XML/PDF ≤ 20 MiB) or sample, OCR auto/off, run extraction, fields with confidence/provenance, validation findings, discrepancies, line items, JSON/CSV download; invoice browser with search/filters; Stage 5 batch results |
| 5 | AI Exception Agent | Stage 6 | decisions, risk distribution, findings by rule and control group, PO/GR/three-way matching, review queue; per invoice: re-run validation (appends), findings with evidence, risk contributions, checks, matches, German drafts with English explanation (editable, downloadable, never sent), English/German explanations, simulated review form, assessment history |
| 6 | Invoice Chatbot | Stage 7 | existing `InvoiceChatbot` (read-only templates, safety refusals, source templates shown), example questions |
| 7 | Business Impact | Stage 8 | assumption form (Apply / Reset), KPI comparison, manual vs assisted by component and month, detection & control, financial waterfall, volume sensitivity, metrics with formulas, CSV/JSON download, save run (append-only), compare saved runs |
| 8 | Data Platform | Stage 2 metadata | connection status, schemas/tables/row counts, freshness, data quality, lineage diagram, explore/download approved datasets (CSV/Parquet), export folders, Power BI export button |

All buttons perform real actions; long operations show spinners; missing tables produce empty states with the
command to run; a missing database shows build instructions. Screenshots: the Stage 8 captures were replaced in Stage 9 by the gallery in [`docs/SCREENSHOT_GALLERY.md`](../SCREENSHOT_GALLERY.md).

## 3. Integration with previous stages

* Stage 2 — Gold tables and metadata are read through constant SQL.
* Stage 3 — gold `process_*` tables, `discovery.event_log` (re-mined with the existing `discover()` on filtered
  logs) and the pm4py renderings in `exports/process_discovery/maps`.
* Stage 4 — gold `automation_*` and `prioritization.*` tables as calculated in Stage 4; Stage 8 reuses its minutes,
  labour cost and costs as simulation defaults.
* Stage 5 — `DocumentProcessor.process_bytes` with the existing safety limits; `document_intelligence.*` batch tables.
* Stage 6 — `run_agent(reprocess=True)` for one invoice, `apply_review`, all `exception_agent.*` tables and views.
* Stage 7 — `render_chat` / `InvoiceChatbot` unchanged (read-only, safety restrictions kept).

## 4. Security and ground-truth isolation

* All dashboard reads use `read_only=True`, `enable_external_access=false`, `lock_configuration=true`: no writes,
  no file reads (the evaluation-label files included). Writes happen only through existing Stage 6 functions
  (re-run, review) and the append-only simulation store.
* Previews/downloads only from approved schemas (`gold`, `simulation`, `prioritization`) and three Stage 6 summary
  views; Bronze/Silver tables with bank or contact data are not offered.
* Uploads: extension allow-list (.xml/.pdf), size limit, no path components, processed in memory by the hardened
  Stage 5 parser (no external entities — tested with an XXE file); never stored or executed.
* No credentials are displayed; the sidebar shows only whether a Groq key is configured.
* Tests: no import of `transmutiq.evaluation` or label loaders in `transmutiq.app` / `transmutiq.simulation`; no
  label tables in any query; a file-access spy over four pages; read-only connection checks; export scans for IBANs
  (mod-97), API keys and label terms.

## 5. Offline execution

No internet, Databricks, Power BI, Claude Code or Groq key is needed. Plotly, Graphviz rendering and the Streamlit
frontend are bundled; usage statistics are disabled. The chatbot defaults to mode `off`; the agent narrative is
optional (`off`/`mock`/`groq`). Verified: Streamlit started headless (`/_stcore/health` → `ok`, all page URLs
200) and all eight pages rendered in a browser (Chrome headless via Playwright) in the build container; on Windows
see README (not executed on Windows by the build).

## 6. Power BI preparation

`scripts/export_powerbi.py` (or the Data Platform button) writes 10 Stage 3/6/8 datasets next to the Stage 2/4
Power BI exports plus `stage8_powerbi_manifest.json`, `transmutiq_semantic_model.json`, `transmutiq_measures.dax`,
`transmutiq_dashboard_spec.json` and `POWER_BI_IMPORT.md`. Details: `docs/powerbi/POWER_BI_INTEGRATION.md`.

## 7. Known limitations

* Single-user local app; concurrent writers to the DuckDB file (e.g. a running pipeline) block saves/reviews until
  they finish (the app reports this).
* Filtered pm4py discovery re-runs on each new filter combination (cached afterwards; a few seconds).
* The Stage 6 finding titles are English; agent explanations exist in English and German.
* Simulation estimates depend on documented assumptions; synthetic, clean data — see the methodology.
* Windows execution documented, not run by the build; the owner's Windows checks are recorded in BUILD_STATUS.
