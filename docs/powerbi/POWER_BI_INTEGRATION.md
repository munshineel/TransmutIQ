# Power BI integration (optional)

> Power BI is **optional**. The working application is the Streamlit app. All data is synthetic (fictional
> NordWerk GmbH); agent decisions are simulated; financial values from the simulation are estimates.

## 1. Generate the files

```bash
python scripts/run_data_pipeline.py --full-refresh   # Stage 2 Gold -> exports/powerbi/<gold tables>.csv + powerbi_model.json
python scripts/run_process_discovery.py --mock
python scripts/run_prioritization.py                 # Stage 4 -> automation_*.csv + prioritization_powerbi_model.json
python scripts/run_exception_agent.py run --full-refresh
python scripts/run_simulation.py                     # saves a simulation run (needed for simulation tables)
python scripts/export_powerbi.py                     # Stage 8 datasets, model, DAX, spec, import notes
```

The Data Platform page has the same "Export Power BI datasets" button. Outputs (git-ignored, regenerated):

| File | Content |
|---|---|
| `exports/powerbi/*.csv` | business-friendly column names (Stage 2, 4 and 8 datasets) |
| `exports/csv/*.csv`, `exports/parquet/*.parquet` | raw column names / typed Parquet, verified by read-back |
| `exports/powerbi/stage8_powerbi_manifest.json` | Stage 8 datasets: description, grain, source, row count, columns and types, paths |
| `exports/powerbi/transmutiq_semantic_model.json` | tables and relationships across Stages 2–8 |
| `exports/powerbi/transmutiq_measures.dax` | suggested measures, each marked `[actual]` or `[estimate]` |
| `exports/powerbi/transmutiq_dashboard_spec.json` | suggested report pages and visuals |
| `exports/powerbi/POWER_BI_IMPORT.md` | short import steps |

Stage 8 datasets: `agent_invoice_decisions`, `agent_findings`, `agent_rule_summary`, `simulation_runs`,
`simulation_metrics`, `simulation_components`, `simulation_invoice_results`, `process_cases`, `process_variants`,
`process_bottlenecks`. No Bronze/Silver tables, bank details, evaluation labels or credentials are exported (tested).

## 2. Suggested semantic model

Star schema around `fact_invoice` (Stage 2): `dim_supplier`, `dim_date`, `dim_employee`. Relationships (many → one,
single direction):

| From | To |
|---|---|
| fact_invoice[supplier_id] | dim_supplier[supplier_id] |
| fact_invoice[invoice_date] | dim_date[date_key] |
| invoice_processing_times[invoice_id], invoice_exceptions[invoice_id] | fact_invoice[invoice_id] |
| agent_invoice_decisions[invoice_id], agent_findings[invoice_id] | fact_invoice[invoice_id] |
| process_cases[invoice_id] | fact_invoice[invoice_id] |
| process_cases[variant_id] | process_variants[variant_id] |
| simulation_invoice_results[invoice_id] | fact_invoice[invoice_id] |
| simulation_invoice_results / simulation_metrics / simulation_components [simulation_id] | simulation_runs[simulation_id] |
| automation_backlog[opportunity_id] | automation_financial_estimates[opportunity_id] |

Use a slicer on `Simulation Runs[Simulation ID]` (single selection) for all simulation measures.

## 3. Suggested DAX measures

| Measure | Definition (short) | Type |
|---|---|---|
| Total Invoices | `COUNTROWS('Fact Invoice')` | actual |
| Total Invoice Value EUR | sum of gross amount where currency = EUR (currencies are never mixed) | actual |
| Agent Straight-Through Rate | share of `APPROVE_SIMULATED` decisions | actual (simulated decisions) |
| Exception Rate | share of decisions other than `APPROVE_SIMULATED` | actual (simulated decisions) |
| Average Processing Time Hours | average receipt → payment hours | actual |
| Automated Invoices / Automation Rate | touchless invoices in the selected simulation run | estimate |
| Manual Hours (Baseline / Assisted) / Hours Saved | sums of simulated minutes / 60 | estimate |
| Estimated Annual Benefit | simulation metric `realizable_savings_annual` | estimate |
| ROI | simulation metric `roi_year1` / 100 | estimate |
| Payback Period Months | simulation metric `payback_months` (blank = no payback) | estimate |

Full DAX: `exports/powerbi/transmutiq_measures.dax`. Keep "estimate" in the titles of visuals that use estimates.

## 4. Dashboard page specification

1. **Executive overview** — cards (Total Invoices, Total Invoice Value EUR, Agent Straight-Through Rate, Exception
   Rate, Hours Saved *estimate*, Estimated Annual Benefit *estimate*), invoices per month, status donut, decisions.
2. **Process** — top-15 variants, bottleneck table.
3. **Exceptions** — findings per rule, risk-score histogram.
4. **Business impact** — baseline vs assisted hours by component (one run), Automation Rate, ROI, Payback
   (*estimates*).

## 5. Import steps (Power BI Desktop)

1. Get Data → Text/CSV (or Folder) → `exports/powerbi/`. File origin **65001 (UTF-8)**, locale **English (United
   States)** so dot decimals and ISO dates are parsed correctly on German Windows.
2. Create the relationships above; mark `dim_date` as date table.
3. Add the measures from `transmutiq_measures.dax`.
4. Build the pages from the specification; label estimates.

Not tested in Power BI Desktop during development (Power BI is not installed in the build environment; the owner
does not have it installed either). The files are verified by CSV/Parquet read-back tests only.
