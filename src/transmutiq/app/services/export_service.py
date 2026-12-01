"""Power BI preparation (optional) and analytical dataset downloads.

``export_powerbi`` writes the Stage 6/8 datasets and key Stage 3 process tables next to the Stage 2 and Stage 4
Power BI exports in ``exports/powerbi`` (business-friendly CSV), ``exports/csv`` and ``exports/parquet`` (raw
columns), verifies every file by reading it back, and writes:

* ``stage8_powerbi_manifest.json`` — datasets, columns, types, row counts, sources, output paths;
* ``transmutiq_semantic_model.json`` — tables of all stages and their relationships;
* ``transmutiq_measures.dax`` — suggested measures, each marked *actual* or *estimate*;
* ``transmutiq_dashboard_spec.json`` — suggested report pages and visuals;
* ``POWER_BI_IMPORT.md`` — import steps.

Only approved analytical data is exported: no Bronze/Silver tables, no bank details, no evaluation labels and no
credentials. Power BI is never required; the Streamlit app is the working application.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from transmutiq.data_platform.exports import friendly_name

MANIFEST = "stage8_powerbi_manifest.json"
MODEL = "transmutiq_semantic_model.json"
MEASURES = "transmutiq_measures.dax"
SPEC = "transmutiq_dashboard_spec.json"
README = "POWER_BI_IMPORT.md"

#: Primary key per table of the semantic model (columns as exported, before friendly renaming). Verified for the
#: Stage 8 datasets at export time (``primary_key_verified``); Stage 2/4 keys are checked by their own pipelines.
PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "fact_invoice": ("invoice_id",), "dim_supplier": ("supplier_id",), "dim_date": ("date_key",),
    "dim_employee": ("employee_id",), "invoice_processing_times": ("invoice_id",),
    "invoice_exceptions": ("invoice_id", "exception_source", "exception_type"),
    "agent_invoice_decisions": ("invoice_id",), "agent_findings": ("finding_id",), "agent_rule_summary": ("rule",),
    "simulation_runs": ("simulation_id",), "simulation_metrics": ("simulation_id", "metric_key", "scenario"),
    "simulation_components": ("simulation_id", "component"),
    "simulation_invoice_results": ("simulation_id", "invoice_id"), "process_cases": ("case_id",),
    "process_variants": ("variant_id",), "process_bottlenecks": ("scope", "item"),
    "automation_backlog": ("opportunity_id",), "automation_financial_estimates": ("opportunity_id",),
}


@dataclass(frozen=True)
class Dataset:
    name: str
    sql: str
    description: str
    source: str
    grain: str


DATASETS: tuple[Dataset, ...] = (
    Dataset("agent_invoice_decisions",
            "SELECT recorded_invoice_id AS invoice_id, audit_id, run_id, supplier_id, invoice_number, currency, "
            "gross_amount, risk_score, risk_band, decision, decision_rule, requires_human_review, review_priority, "
            "finding_count, critical_finding_count, blocking_finding_count, processed_at, agent_version "
            "FROM exception_agent.v_latest_assessments WHERE source = 'operational_record' ORDER BY invoice_id",
            "Latest simulated Stage 6 decision per recorded invoice (no payment or approval is executed).",
            "exception_agent.v_latest_assessments", "one row per invoice"),
    Dataset("agent_findings",
            "SELECT f.finding_id, f.invoice_key AS invoice_id, f.audit_id, f.rule, f.check_name, f.severity, "
            "f.risk_points, f.blocks_approval, f.critical_control, f.line_number, f.recommended_action "
            "FROM exception_agent.agent_findings f JOIN exception_agent.v_latest_assessments a USING (audit_id) "
            "ORDER BY f.invoice_key, f.rule, f.finding_id",
            "Findings of the latest assessment per invoice (masked values are not exported).",
            "exception_agent.agent_findings", "one row per finding"),
    Dataset("agent_rule_summary",
            "SELECT rule, check_name, severity, risk_points, blocks_approval, findings, invoices "
            "FROM exception_agent.v_rule_summary ORDER BY invoices DESC",
            "Findings and affected invoices per rule.", "exception_agent.v_rule_summary", "one row per rule"),
    Dataset("simulation_runs",
            "SELECT simulation_id, executed_at, name, methodology_version, config_hash, dataset_fingerprint, source, "
            "invoice_population, months_observed, agent_run_id, metrics_signature FROM simulation.simulation_runs "
            "ORDER BY executed_at", "Saved before/after simulation runs (metadata).", "simulation.simulation_runs",
            "one row per run"),
    Dataset("simulation_metrics",
            "SELECT simulation_id, metric_key, label, scenario, value, unit, basis, formula "
            "FROM simulation.simulation_metrics ORDER BY simulation_id, metric_key, scenario",
            "Metrics of every saved run with basis (measured / estimated / derived) and formula.",
            "simulation.simulation_metrics", "one row per run and metric"),
    Dataset("simulation_components",
            "SELECT simulation_id, component, label, baseline_hours, assisted_hours, hours_saved "
            "FROM simulation.simulation_components ORDER BY simulation_id, component",
            "Manual hours per work component, baseline vs assisted.", "simulation.simulation_components",
            "one row per run and component"),
    Dataset("simulation_invoice_results",
            "SELECT simulation_id, invoice_id, month, invoice_format, decision, baseline_minutes, assisted_minutes, "
            "touchless_baseline, touchless_assisted, baseline_cycle_hours, assisted_cycle_hours, downstream_problem, "
            "problem_stopped_before_payment FROM simulation.simulation_invoice_results ORDER BY simulation_id, "
            "invoice_id", "Per-invoice simulation results.", "simulation.simulation_invoice_results",
            "one row per run and invoice"),
    Dataset("process_cases",
            "SELECT case_id, invoice_id, supplier_id, variant_id, event_count, has_rework, has_exception, "
            "throughput_hours, observed_case_status FROM gold.process_cases ORDER BY case_id",
            "Discovered cases (Stage 3).", "gold.process_cases", "one row per case"),
    Dataset("process_variants",
            "SELECT variant_id, variant_rank, variant, activity_count, case_count, share_of_cases, is_unusual, "
            "has_rework, has_exception, median_throughput_hours FROM gold.process_variants ORDER BY variant_rank",
            "Discovered process variants (Stage 3).", "gold.process_variants", "one row per variant"),
    Dataset("process_bottlenecks",
            "SELECT scope, item, affected_cases, median_hours, p90_hours, share_over_threshold, is_bottleneck, "
            "bottleneck_rank FROM gold.process_bottlenecks ORDER BY bottleneck_rank NULLS LAST",
            "Bottleneck indicators (Stage 3).", "gold.process_bottlenecks", "one row per activity/transition"),
)

RELATIONSHIPS: tuple[tuple[str, str, str, str], ...] = (
    ("fact_invoice", "supplier_id", "dim_supplier", "supplier_id"),
    ("fact_invoice", "invoice_date", "dim_date", "date_key"),
    ("invoice_processing_times", "invoice_id", "fact_invoice", "invoice_id"),
    ("invoice_exceptions", "invoice_id", "fact_invoice", "invoice_id"),
    ("agent_invoice_decisions", "invoice_id", "fact_invoice", "invoice_id"),
    ("agent_findings", "invoice_id", "fact_invoice", "invoice_id"),
    ("process_cases", "invoice_id", "fact_invoice", "invoice_id"),
    ("process_cases", "variant_id", "process_variants", "variant_id"),
    ("simulation_invoice_results", "invoice_id", "fact_invoice", "invoice_id"),
    ("simulation_invoice_results", "simulation_id", "simulation_runs", "simulation_id"),
    ("simulation_metrics", "simulation_id", "simulation_runs", "simulation_id"),
    ("simulation_components", "simulation_id", "simulation_runs", "simulation_id"),
    ("automation_backlog", "opportunity_id", "automation_financial_estimates", "opportunity_id"),
)

MEASURES_DAX = """// TransmutIQ suggested DAX measures (fictional NordWerk GmbH, synthetic data).
// [actual]   = counted from operational records / agent outputs
// [estimate] = depends on documented simulation assumptions (minutes, labour cost, realizable factor, costs)
// Simulation measures assume a slicer on 'Simulation Runs'[Simulation ID] selecting ONE run.

Total Invoices = COUNTROWS ( 'Fact Invoice' )                                                  // [actual]
Total Invoice Value EUR = CALCULATE ( SUM ( 'Fact Invoice'[Gross Amount] ), 'Fact Invoice'[Currency] = "EUR" )  // [actual]
Agent Straight-Through Rate = DIVIDE ( CALCULATE ( COUNTROWS ( 'Agent Invoice Decisions' ),
    'Agent Invoice Decisions'[Decision] = "APPROVE_SIMULATED" ), COUNTROWS ( 'Agent Invoice Decisions' ) )  // [actual]
Exception Rate = DIVIDE ( CALCULATE ( COUNTROWS ( 'Agent Invoice Decisions' ),
    'Agent Invoice Decisions'[Decision] <> "APPROVE_SIMULATED" ), COUNTROWS ( 'Agent Invoice Decisions' ) )  // [actual]
Average Processing Time Hours = AVERAGE ( 'Invoice Processing Times'[Receipt To Payment Hours] )  // [actual]
Automated Invoices = CALCULATE ( COUNTROWS ( 'Simulation Invoice Results' ),
    'Simulation Invoice Results'[Touchless Assisted] = TRUE () )                                 // [estimate]
Automation Rate = DIVIDE ( [Automated Invoices], COUNTROWS ( 'Simulation Invoice Results' ) )  // [estimate]
Manual Hours Baseline = DIVIDE ( SUM ( 'Simulation Invoice Results'[Baseline Minutes] ), 60 )   // [estimate]
Manual Hours Assisted = DIVIDE ( SUM ( 'Simulation Invoice Results'[Assisted Minutes] ), 60 )   // [estimate]
Manual Hours = [Manual Hours Assisted]                                                         // [estimate]
Hours Saved = [Manual Hours Baseline] - [Manual Hours Assisted]                                // [estimate]
Estimated Annual Benefit = CALCULATE ( MAX ( 'Simulation Metrics'[Value] ),
    'Simulation Metrics'[Metric Key] = "realizable_savings_annual" )                             // [estimate]
ROI = CALCULATE ( MAX ( 'Simulation Metrics'[Value] ), 'Simulation Metrics'[Metric Key] = "roi_year1" ) / 100  // [estimate]
Payback Period Months = CALCULATE ( MAX ( 'Simulation Metrics'[Value] ),
    'Simulation Metrics'[Metric Key] = "payback_months" )                                        // [estimate]; blank = no payback
"""

DASHBOARD_SPEC = {
    "notice": "Specification only; the working application is the Streamlit app. Synthetic data.",
    "pages": [
        {"page": "Executive overview", "visuals": [
            "Cards: Total Invoices, Total Invoice Value EUR, Agent Straight-Through Rate, Exception Rate, "
            "Hours Saved (estimate), Estimated Annual Benefit (estimate)",
            "Line: invoices per month (Fact Invoice by Dim Date[Year Month])",
            "Donut: Fact Invoice[Processing Status]", "Bar: Agent Invoice Decisions[Decision]"]},
        {"page": "Process", "visuals": ["Bar: Process Variants[Case Count] by Variant Rank (top 15)",
                                        "Table: Process Bottlenecks where Is Bottleneck"]},
        {"page": "Exceptions", "visuals": ["Bar: Agent Rule Summary[Invoices] by Rule",
                                           "Histogram: Agent Invoice Decisions[Risk Score]"]},
        {"page": "Business impact", "visuals": [
            "Clustered bar: Simulation Components baseline vs assisted hours (one run)",
            "Cards: Automation Rate, ROI, Payback Period Months (estimates; label them as such)"]},
    ],
}

README_TEXT = """# Power BI import (optional)

1. Run `python scripts/run_data_pipeline.py --full-refresh`, `run_prioritization.py`, `run_exception_agent.py run`,
   `run_simulation.py` and `python scripts/export_powerbi.py` (or the "Export Power BI datasets" button).
2. Power BI Desktop → Get Data → Text/CSV (or Folder) → `exports/powerbi/`. File origin 65001 (UTF-8), locale
   English (United States) so dot decimals and ISO dates parse on German systems.
3. Create the relationships listed in `transmutiq_semantic_model.json` (single direction, many → one).
4. Add the measures from `transmutiq_measures.dax`; keep the [estimate] labels visible in visual titles.
5. Add a slicer on Simulation Runs[Simulation ID] (one run) for the simulation measures.

All data is synthetic (fictional NordWerk GmbH). Agent decisions are simulated. Estimates depend on the
assumptions documented in docs/methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md.
"""


def _verify(df: pd.DataFrame, csv_path: Path, parquet_path: Path) -> None:
    back = pd.read_csv(csv_path)
    if len(back) != len(df) or list(back.columns) != list(df.columns):
        raise RuntimeError(f"read-back mismatch for {csv_path.name}")
    pq = pd.read_parquet(parquet_path)
    if len(pq) != len(df) or list(pq.columns) != list(df.columns):
        raise RuntimeError(f"read-back mismatch for {parquet_path.name}")


def export_powerbi(db_path: Path, exports_dir: Path) -> dict[str, Any]:
    dirs = {k: exports_dir / k for k in ("csv", "parquet", "powerbi")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path), read_only=True,
                         config={"enable_external_access": False, "lock_configuration": True})
    entries, skipped = [], []
    try:
        for ds in DATASETS:
            try:
                df = con.execute(ds.sql).df()
            except duckdb.CatalogException:
                skipped.append({"dataset": ds.name, "reason": f"{ds.source} not available (run the earlier stage)"})
                continue
            raw_csv, pq, pbi = dirs["csv"] / f"{ds.name}.csv", dirs["parquet"] / f"{ds.name}.parquet", \
                dirs["powerbi"] / f"{ds.name}.csv"
            df.to_csv(raw_csv, index=False, encoding="utf-8", lineterminator="\n")
            df.to_parquet(pq, index=False)
            _verify(df, raw_csv, pq)
            pk = PRIMARY_KEYS.get(ds.name)
            pk_ok = bool(pk) and all(c in df.columns for c in pk) and not df.duplicated(list(pk)).any() \
                and not df[list(pk)].isna().any().any()
            friendly = df.rename(columns={c: friendly_name(c) for c in df.columns})
            friendly.to_csv(pbi, index=False, encoding="utf-8", lineterminator="\n")
            entries.append({
                "dataset": ds.name, "description": ds.description, "grain": ds.grain, "source": ds.source,
                "record_count": len(df), "primary_key": list(pk or ()), "primary_key_verified": pk_ok,
                "columns": [{"name": c, "powerbi_name": friendly_name(c), "type": str(t)}
                            for c, t in df.dtypes.items()],
                "outputs": {"csv": f"exports/csv/{raw_csv.name}", "parquet": f"exports/parquet/{pq.name}",
                            "powerbi_csv": f"exports/powerbi/{pbi.name}"}})
    finally:
        con.close()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    manifest = {"generated_at": now, "notice": "Fictional NordWerk GmbH; synthetic data; simulated decisions.",
                "datasets": entries, "skipped": skipped,
                "related_manifests": ["exports/powerbi/powerbi_model.json (Stage 2 Gold)",
                                      "exports/powerbi/prioritization_powerbi_model.json (Stage 4)"]}
    model = {"model": "TransmutIQ AP transformation (Stages 2-8)", "generated_at": now,
             "tables": sorted({r[0] for r in RELATIONSHIPS} | {r[2] for r in RELATIONSHIPS} |
                              {e["dataset"] for e in entries}),
             "relationships": [{"from_table": a, "from_column": b, "to_table": c, "to_column": d,
                                "cardinality": "many-to-one", "cross_filter": "single"}
                               for a, b, c, d in RELATIONSHIPS],
             "primary_keys": {t: list(k) for t, k in sorted(PRIMARY_KEYS.items())},
             "foreign_keys": [{"table": a, "columns": [b], "references": f"{c}({d})"} for a, b, c, d in RELATIONSHIPS],
             "measures_file": MEASURES}
    (dirs["powerbi"] / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (dirs["powerbi"] / MODEL).write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (dirs["powerbi"] / MEASURES).write_text(MEASURES_DAX, encoding="utf-8")
    (dirs["powerbi"] / SPEC).write_text(json.dumps(DASHBOARD_SPEC, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8")
    (dirs["powerbi"] / README).write_text(README_TEXT, encoding="utf-8")
    return manifest


def frame_to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, lineterminator="\n").encode("utf-8")
