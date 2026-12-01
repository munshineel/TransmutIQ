# Power BI Guide (optional handover package)

> **Status on 2026-12-01.** TransmutIQ produces a Power BI **import package** (CSV, Parquet, model description,
> DAX measures, page specification). **No Power BI report file (.pbix/.pbip) exists.** The package has **not**
> been opened in Power BI Desktop, because Power BI is not installed in the build environment or on the owner's
> laptop. The files are verified by CSV/Parquet read-back tests and primary-key checks only. **Streamlit is the
> working application.** All data is synthetic (fictional NordWerk GmbH), agent decisions are simulated, and
> simulation figures are estimates.

## 1. Generate the package

```bash
python scripts/run_demo.py          # offline; builds the warehouse and calls scripts/export_powerbi.py at the end
# or, after any manual rebuild:
python scripts/export_powerbi.py    # also available as "Export Power BI datasets" on the Data Platform page
```

Everything is written to `exports/` (git-ignored and regenerated on every run):

| Location | Content |
|---|---|
| `exports/powerbi/*.csv` | Business-friendly column names ("Gross Amount") for the Gold, Stage 4 and Stage 8 datasets |
| `exports/csv/*.csv` · `exports/parquet/*.parquet` | The same data with raw column names / typed Parquet (verified by read-back) |
| `exports/powerbi/powerbi_model.json` | Stage 2 Gold star schema: tables, columns, types, descriptions, relationships |
| `exports/powerbi/prioritization_powerbi_model.json` · `prioritization_dashboard_spec.json` | Stage 4 automation datasets and their page spec |
| `exports/powerbi/stage8_powerbi_manifest.json` | Stage 8 datasets: description, grain, source, row count, columns/types, **primary key and its verification** |
| `exports/powerbi/transmutiq_semantic_model.json` | Combined model for Stages 2–8: tables, **primary keys**, **foreign keys**, relationships |
| `exports/powerbi/transmutiq_measures.dax` | Suggested measures, each tagged `[actual]` or `[estimate]` |
| `exports/powerbi/transmutiq_dashboard_spec.json` | Suggested report pages and visuals |
| `exports/powerbi/POWER_BI_IMPORT.md` | Short import checklist |

Excluded from export by design (and tested): Bronze/Silver tables, evaluation labels, unmasked bank details,
credentials.

## 2. Suggested star schema

```mermaid
erDiagram
  DIM_SUPPLIER ||--o{ FACT_INVOICE : supplier_id
  DIM_DATE ||--o{ FACT_INVOICE : "invoice_date = date_key"
  FACT_INVOICE ||--o| INVOICE_PROCESSING_TIMES : invoice_id
  FACT_INVOICE ||--o{ INVOICE_EXCEPTIONS : invoice_id
  FACT_INVOICE ||--o| AGENT_INVOICE_DECISIONS : invoice_id
  FACT_INVOICE ||--o{ AGENT_FINDINGS : invoice_id
  FACT_INVOICE ||--o| PROCESS_CASES : invoice_id
  PROCESS_VARIANTS ||--o{ PROCESS_CASES : variant_id
  FACT_INVOICE ||--o{ SIMULATION_INVOICE_RESULTS : invoice_id
  SIMULATION_RUNS ||--o{ SIMULATION_INVOICE_RESULTS : simulation_id
  SIMULATION_RUNS ||--o{ SIMULATION_METRICS : simulation_id
  SIMULATION_RUNS ||--o{ SIMULATION_COMPONENTS : simulation_id
  AUTOMATION_FINANCIAL_ESTIMATES ||--o| AUTOMATION_BACKLOG : opportunity_id
```

`fact_invoice` is the central fact table, with one row per recorded invoice. `dim_supplier`, `dim_date` and
`dim_employee` are its dimensions. The agent, process and simulation tables hang off `fact_invoice[invoice_id]`
or `simulation_runs[simulation_id]`. All relationships are **many → one, single cross-filter direction**.

## 3. Keys and relationships

| Table | Primary key | Foreign keys → referenced table |
|---|---|---|
| fact_invoice | invoice_id | supplier_id → dim_supplier(supplier_id); invoice_date → dim_date(date_key) |
| dim_supplier | supplier_id | — |
| dim_date | date_key | — |
| dim_employee | employee_id | (not related by default; join on approver/owner columns if needed) |
| invoice_processing_times | invoice_id | invoice_id → fact_invoice(invoice_id) |
| invoice_exceptions | invoice_id, exception_source, exception_type | invoice_id → fact_invoice(invoice_id) |
| agent_invoice_decisions | invoice_id | invoice_id → fact_invoice(invoice_id) |
| agent_findings | finding_id | invoice_id → fact_invoice(invoice_id) |
| agent_rule_summary | rule | — |
| process_cases | case_id | invoice_id → fact_invoice(invoice_id); variant_id → process_variants(variant_id) |
| process_variants | variant_id | — |
| process_bottlenecks | scope, item | — |
| simulation_runs | simulation_id | — |
| simulation_metrics | simulation_id, metric_key, scenario | simulation_id → simulation_runs(simulation_id) |
| simulation_components | simulation_id, component | simulation_id → simulation_runs(simulation_id) |
| simulation_invoice_results | simulation_id, invoice_id | simulation_id → simulation_runs; invoice_id → fact_invoice |
| automation_backlog | opportunity_id | opportunity_id → automation_financial_estimates(opportunity_id) |
| automation_financial_estimates | opportunity_id | — |

Primary keys of the ten Stage 8 datasets are checked for uniqueness and non-null values at every export
(`primary_key_verified` in the manifest). The Stage 2 Gold keys are covered by the pipeline's data-quality checks.
On 2026-12-01 every key above was confirmed unique in the demo export.

Power BI needs single-column keys for relationships. For composite keys, either relate only on `invoice_id` /
`simulation_id` as above, or add a calculated key column in Power Query.

## 4. Date table

`dim_date` (589 rows, 2025-01-10 → 2026-08-21) covers the synthetic history plus a margin. Columns: Date Key,
Year, Quarter, Month, Year Month, Month Start, Month Name, ISO Day Of Week, ISO Week, Is Weekend,
Is In Data Period. In Power BI, **Mark as date table** on `Date Key`. Relate it to `fact_invoice[invoice_date]`.
For other dates (received, paid), add inactive relationships and use `USERELATIONSHIP`.

## 5. Measures

| Measure | Definition (short) | Type |
|---|---|---|
| Total Invoices | `COUNTROWS('Fact Invoice')` | actual |
| Total Invoice Value EUR | Sum of gross amount where currency = EUR (currencies are never summed together) | actual |
| Agent Straight-Through Rate | Share of `APPROVE_SIMULATED` decisions | actual (simulated decisions) |
| Exception Rate | Share of decisions other than `APPROVE_SIMULATED` | actual (simulated decisions) |
| Average Processing Time Hours | Average receipt → payment hours | actual |
| Automated Invoices / Automation Rate | Touchless invoices in the selected simulation run | estimate |
| Manual Hours Baseline / Assisted, Hours Saved | Sums of simulated minutes / 60 | estimate |
| Estimated Annual Benefit | Simulation metric `realizable_savings_annual` (scenario `result`) | estimate |
| ROI | Simulation metric `roi_year1` / 100 | estimate |
| Payback Period Months | Simulation metric `payback_months` (blank = no payback within the horizon) | estimate |

The full DAX is in `exports/powerbi/transmutiq_measures.dax`. Simulation measures need a slicer on
`Simulation Runs[Simulation ID]` with **one** run selected. Keep "estimate" in the titles of visuals that use
estimates.

## 6. Suggested report pages

1. **Executive overview.** Cards: Total Invoices, Total Invoice Value EUR, Agent Straight-Through Rate,
   Exception Rate, Hours Saved *(estimate)*, Estimated Annual Benefit *(estimate)*. Invoices per month, status donut,
   decision split.
2. **Process.** Top-15 variants, bottleneck table (`Is Bottleneck`), waiting time by activity.
3. **Exceptions.** Findings per rule, risk-score histogram, supplier ranking.
4. **Automation.** Opportunity ranking and ROI per opportunity (Stage 4 page spec).
5. **Business impact.** Baseline vs assisted hours by component (one run), Automation Rate, ROI, Payback
   *(estimates)*.

Machine-readable versions: `transmutiq_dashboard_spec.json` and `prioritization_dashboard_spec.json`.

## 7. Import steps (Power BI Desktop, Windows)

1. **Get Data → Folder** (or Text/CSV) → `exports\powerbi\`. Set File origin **65001: Unicode (UTF-8)** and
   locale **English (United States)**, so dot decimals and ISO dates parse correctly on German Windows.
2. Load the tables you need. Parquet (`exports\parquet\`) is an alternative with typed columns, via Get Data → Parquet.
3. Create the relationships from section 3. Mark `dim_date` as the date table.
4. Add the measures from `transmutiq_measures.dax` (New measure, then paste).
5. Build the pages from section 6. Add a footer: "Fictional NordWerk GmbH · synthetic data · simulated decisions".

## 8. Refresh

- The CSV/Parquet files are a **snapshot**. To refresh, rebuild with `python scripts/run_demo.py` (or the
  individual stage scripts plus `scripts/export_powerbi.py`), then press **Refresh** in Power BI Desktop. File
  names and columns are stable between runs.
- Saving a new simulation run on the Business Impact page and exporting again adds a row to `simulation_runs`.
  Select the run with the slicer.
- Scheduled refresh in the Power BI Service would need a gateway with access to the folder, or a cloud source
  such as Databricks (see [DATABRICKS_SETUP.md](DATABRICKS_SETUP.md)). Neither has been set up.

## 9. Known limitations

- No `.pbix`/`.pbip` file. The model, measures and pages are specifications that have not been verified in Power BI.
- Composite keys need a calculated key column for direct relationships.
- `dim_employee` is not related by default.
- Multi-currency amounts (EUR, GBP) must be filtered by currency. There is no FX conversion.
- The data is a synthetic snapshot ending 2026-06-30. Nothing reflects real business performance.
