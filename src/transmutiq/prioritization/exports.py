"""Stage 4 exports: CSV, Parquet and Power BI-ready CSV with read-back verification and a manifest.

Layout (default output directory ``exports/``, shared with the Stage 2 exports but with
distinct dataset names, a separate manifest and a separate Power BI model)::

    csv/automation_<dataset>.csv              snake_case columns, UTF-8, comma, dot decimals, LF
    parquet/automation_<dataset>.parquet      typed columns, snappy
    powerbi/automation_<dataset>.csv          business-friendly column names
    powerbi/prioritization_powerbi_model.json tables, columns, types, relationships, measures
    powerbi/prioritization_dashboard_spec.json report pages and visuals (specification only; Stage 8 builds dashboards)
    prioritization_export_manifest.json       datasets, counts, schemas, hashes, sources, read-back status
    reports/prioritization_summary.json       run summary (rankings, portfolio, checks)
    reports/prioritization_report.md          human-readable report

Every CSV and Parquet file is read back and compared row-for-row and type-for-type with its
Gold table. Only Gold tables are exported, so labels can never reach an export.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from transmutiq.config.logging_config import get_logger
from transmutiq.data_platform.database import Database
from transmutiq.data_platform.exports import ExportError, _sql_str, _verify_csv, _verify_parquet, friendly_name
from transmutiq.data_platform.gold import GoldDataset
from transmutiq.data_platform.ingestion import file_sha256

logger = get_logger(__name__)

MANIFEST_NAME = "prioritization_export_manifest.json"
POWERBI_MODEL_NAME = "prioritization_powerbi_model.json"
DASHBOARD_SPEC_NAME = "prioritization_dashboard_spec.json"
SUMMARY_NAME = "prioritization_summary.json"
REPORT_NAME = "prioritization_report.md"

_EXTRA_TOKENS = {"Roi": "ROI", "Fte": "FTE", "Eur": "EUR", "Pct": "%"}

POWERBI_RELATIONSHIPS: tuple[tuple[str, str, str, str], ...] = (
    ("automation_opportunity_scores", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_scenario_analysis", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_financial_estimates", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_roi_comparison", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_payback_analysis", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_feasibility_assessment", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_weight_sensitivity", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_financial_sensitivity", "opportunity_id", "automation_backlog", "opportunity_id"),
    ("automation_scenario_analysis", "scenario", "automation_portfolio_summary", "scenario"),
)

POWERBI_MEASURES: tuple[dict[str, str], ...] = (
    {"table": "automation_scenario_analysis", "name": "Annual Hours Saved",
     "dax": "SUM('automation_scenario_analysis'[Annual Hours Saved])"},
    {"table": "automation_scenario_analysis", "name": "Realizable Savings",
     "dax": "SUM('automation_scenario_analysis'[Annual Gross Benefit])"},
    {"table": "automation_scenario_analysis", "name": "Net Annual Benefit",
     "dax": "SUM('automation_scenario_analysis'[Net Annual Benefit])"},
    {"table": "automation_scenario_analysis", "name": "Implementation Cost",
     "dax": "SUM('automation_scenario_analysis'[Implementation Cost])"},
    {"table": "automation_scenario_analysis", "name": "Portfolio ROI %",
     "dax": "DIVIDE([Realizable Savings] - SUM('automation_scenario_analysis'[Annual Recurring Cost]) - "
            "[Implementation Cost], [Implementation Cost]) * 100"},
)

DASHBOARD_SPEC: dict[str, Any] = {
    "title": "TransmutIQ - Automation Opportunity Prioritisation (synthetic NordWerk GmbH)",
    "status": "Specification only. The integrated dashboard is built in Stage 8.",
    "global_filters": [{"field": "automation_scenario_analysis[Scenario]", "default": "base"}],
    "banner": "Synthetic data. Estimated benefits from measured volumes and documented assumptions; not achieved savings.",
    "pages": [
        {"page": "1. Ranked backlog", "visuals": [
            {"type": "table", "table": "automation_backlog",
             "fields": ["Priority Rank", "Opportunity Name", "Priority Score", "Priority Tier", "Evidence Confidence",
                        "Net Annual Benefit", "Payback Status", "Recommendation"], "sort": "Priority Rank asc"},
            {"type": "bar", "table": "automation_backlog", "axis": "Opportunity Name", "value": "Priority Score"},
            {"type": "card", "table": "automation_portfolio_summary", "value": "Modelled AP Manual Hours Per Month Base"}]},
        {"page": "2. Score breakdown", "visuals": [
            {"type": "stacked_bar", "table": "automation_opportunity_scores", "axis": "Opportunity Name",
             "value": "Weighted Contribution", "legend": "Dimension"},
            {"type": "matrix", "table": "automation_opportunity_scores", "rows": "Opportunity Name",
             "columns": "Dimension", "values": "Normalized Score", "tooltip": ["Raw Value", "Evidence Type"]}]},
        {"page": "3. Business case", "visuals": [
            {"type": "clustered_bar", "table": "automation_scenario_analysis", "axis": "Opportunity Name",
             "values": ["Potential Cost Avoidance", "Annual Gross Benefit", "Annual Recurring Cost",
                        "Net Annual Benefit"], "note": "keeps capacity, cost avoidance, realizable and net separate"},
            {"type": "table", "table": "automation_roi_comparison",
             "fields": ["Opportunity Name", "ROI % Conservative", "ROI % Base", "ROI % Optimistic"]},
            {"type": "kpi_cards", "table": "automation_portfolio_summary",
             "values": ["Annual Hours Saved", "Annual Gross Benefit", "Implementation Cost", "Portfolio ROI %"]}]},
        {"page": "4. Payback and break-even", "visuals": [
            {"type": "table", "table": "automation_payback_analysis",
             "fields": ["Opportunity Name", "Scenario", "Payback Months", "Payback Status",
                        "Max Implementation Cost Within Horizon", "Break Even Monthly Volume"]},
            {"type": "scatter", "table": "automation_backlog", "x": "Implementation Cost",
             "y": "Annual Gross Benefit", "size": "Priority Score", "label": "Opportunity Name"}]},
        {"page": "5. Feasibility and evidence", "visuals": [
            {"type": "scatter", "table": "automation_feasibility_assessment", "x": "Readiness Index",
             "y": "Automation Feasibility 1 To 5", "label": "Opportunity Name"},
            {"type": "table", "table": "automation_scoring_assumptions",
             "fields": ["Category", "Opportunity ID", "Parameter", "Value Numeric", "Unit", "Evidence Type", "Basis"]}]},
        {"page": "6. Sensitivity", "visuals": [
            {"type": "heatmap", "table": "automation_weight_sensitivity", "rows": "Opportunity ID",
             "columns": "Weight Scenario", "values": "Priority Rank"},
            {"type": "tornado", "table": "automation_financial_sensitivity", "axis": "Driver Label",
             "value": "Net Annual Benefit Change", "filter": "one opportunity"}]},
    ],
}


def stage4_friendly_name(column: str) -> str:
    name = friendly_name(column)
    return " ".join(_EXTRA_TOKENS.get(t, t) for t in name.split(" "))


def _rel(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _remove_stale(output_dir: Path, current: set[str], project_root: Path) -> None:
    manifest = output_dir / MANIFEST_NAME
    if not manifest.is_file():
        return
    try:
        previous = json.loads(manifest.read_text(encoding="utf-8")).get("datasets", [])
    except json.JSONDecodeError:
        return
    for entry in previous:
        if entry.get("dataset") in current:
            continue
        for rel in entry.get("outputs", {}).values():
            for candidate in (project_root / rel, Path(rel)):
                if candidate.is_file() and candidate.suffix in (".csv", ".parquet"):
                    candidate.unlink()
                    break


def export_prioritization(db: Database, datasets: list[GoldDataset], output_dir: Path, project_root: Path,
                          run_id: str, summary: dict[str, Any]) -> list[Path]:
    dirs = {name: output_dir / name for name in ("csv", "parquet", "powerbi", "reports")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    _remove_stale(output_dir, {d.name for d in datasets}, project_root)
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    written: list[Path] = []
    entries: list[dict[str, Any]] = []
    pbi_tables: list[dict[str, Any]] = []
    for ds in datasets:
        columns = db.fetchall(f"SELECT column_name, column_type FROM (DESCRIBE {ds.table})")
        names = [c for c, _ in columns]
        friendly = [stage4_friendly_name(c) for c in names]
        if len(set(friendly)) != len(friendly):
            raise ExportError(f"friendly column names of {ds.table} are not unique")
        ordered = f"SELECT * FROM {ds.table} ORDER BY ALL"
        csv_path = dirs["csv"] / f"{ds.name}.csv"
        pq_path = dirs["parquet"] / f"{ds.name}.parquet"
        pbi_path = dirs["powerbi"] / f"{ds.name}.csv"
        db.execute(f"COPY ({ordered}) TO {_sql_str(csv_path)} (FORMAT CSV, HEADER, DELIMITER ',')")
        db.execute(f"COPY ({ordered}) TO {_sql_str(pq_path)} (FORMAT PARQUET, COMPRESSION SNAPPY)")
        renamed = ", ".join(f'"{c}" AS "{f}"' for c, f in zip(names, friendly))
        db.execute(f"COPY (SELECT {renamed} FROM ({ordered})) TO {_sql_str(pbi_path)} (FORMAT CSV, HEADER, DELIMITER ',')")
        _verify_csv(db, ds.table, csv_path, names)
        _verify_csv(db, ds.table, pbi_path, friendly)
        _verify_parquet(db, ds.table, pq_path)
        count = db.row_count("gold", ds.name)
        entries.append({
            "dataset": ds.name, "table": ds.table, "description": ds.description, "grain": ds.grain,
            "record_count": count,
            "columns": [{"name": c, "powerbi_name": f, "type": t} for (c, t), f in zip(columns, friendly)],
            "source_tables": list(ds.source_tables), "sql_file": _rel(ds.sql_file, project_root),
            "outputs": {"csv": _rel(csv_path, project_root), "parquet": _rel(pq_path, project_root),
                        "powerbi_csv": _rel(pbi_path, project_root)},
            "csv_sha256": file_sha256(csv_path), "read_back_verified": True,
        })
        pbi_tables.append({"table": ds.name, "file": pbi_path.name, "description": ds.description, "grain": ds.grain,
                           "columns": [{"name": f, "source_column": c, "type": t}
                                       for (c, t), f in zip(columns, friendly)]})
        written += [csv_path, pq_path, pbi_path]
        logger.info("exported %s (%d rows)", ds.table, count)

    exported = {d.name for d in datasets}
    model = {
        "model": "TransmutIQ automation prioritisation (Stage 4 Gold layer)",
        "disclaimer": "Fictional company NordWerk GmbH; all data is synthetic. Financial figures are estimates.",
        "generated_at": generated_at,
        "import_notes": [
            "UTF-8 CSV, header row, comma delimiter, dot decimal separator. In Power BI Desktop use Get Data > "
            "Text/CSV with File Origin 65001 (UTF-8) and Locale 'English (United States)'.",
            "Monetary columns are in the currency of the row's 'Currency' column (EUR). Ratios are 0-1; scores 0-100.",
        ],
        "tables": pbi_tables,
        "relationships": [
            {"from_table": a, "from_column": stage4_friendly_name(b), "to_table": c,
             "to_column": stage4_friendly_name(d), "cardinality": "many-to-one"}
            for a, b, c, d in POWERBI_RELATIONSHIPS if a in exported and c in exported],
        "measures": list(POWERBI_MEASURES),
    }
    files = {
        dirs["powerbi"] / POWERBI_MODEL_NAME: model,
        dirs["powerbi"] / DASHBOARD_SPEC_NAME: DASHBOARD_SPEC,
        dirs["reports"] / SUMMARY_NAME: {"run_id": run_id, "generated_at": generated_at, **summary},
    }
    for path, payload in files.items():
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8",
                        newline="\n")
        written.append(path)
    report = dirs["reports"] / REPORT_NAME
    report.write_text(render_report(summary), encoding="utf-8", newline="\n")
    written.append(report)
    manifest = {
        "manifest": "TransmutIQ Stage 4 prioritisation exports",
        "disclaimer": "Fictional company NordWerk GmbH; all data is synthetic. Ground-truth labels are never read or "
                      "exported. Financial figures are estimates, not achieved savings.",
        "run_id": run_id, "generated_at": generated_at,
        "formats": {"csv": "UTF-8, header, comma, dot decimals, ISO dates, empty = null, LF line endings",
                    "parquet": "typed columns, snappy", "powerbi": "CSV with business-friendly column names"},
        "datasets": entries,
        "other_files": [_rel(p, project_root) for p in [*files, report]],
    }
    manifest_path = output_dir / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
                             newline="\n")
    written.append(manifest_path)
    return written


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return str(value)


def render_report(summary: dict[str, Any]) -> str:
    lines = ["# TransmutIQ Stage 4 - automation prioritisation report", "", f"> {summary['disclaimer']}", "",
             "## Ranked backlog (base scenario)", "",
             "| Rank | Opportunity | Score | Tier | Evidence | Hours saved / yr | Realizable savings | Recurring | "
             "Net / yr | Implementation | ROI % | Payback | Recommendation |",
             "|---:|---|---:|---|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for r in summary["ranking"]:
        payback = _fmt(r["payback_months"]) if r["payback_months"] is not None else r["payback_status"]
        lines.append(f"| {r['priority_rank']} | {r['opportunity_id']} {r['opportunity_name']} | "
                     f"{_fmt(r['priority_score'])} | {r['priority_tier']} | {r['evidence_confidence']} | "
                     f"{_fmt(r['annual_hours_saved'], 1)} | {_fmt(r['annual_gross_benefit'])} | "
                     f"{_fmt(r['annual_recurring_cost'])} | {_fmt(r['net_annual_benefit'])} | "
                     f"{_fmt(r['implementation_cost'])} | {_fmt(r['roi_pct'])} | {payback} | {r['recommendation']} |")
    lines += ["", "## Portfolio by scenario", "",
              "| Scenario | Hours saved / yr | FTE | Cost avoidance | Realizable savings | Recurring | Net / yr | "
              "Implementation | Portfolio ROI % |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for p in summary["portfolio"]:
        lines.append(f"| {p['scenario']} | {_fmt(p['annual_hours_saved'], 1)} | {_fmt(p['capacity_released_fte'], 3)} | "
                     f"{_fmt(p['potential_cost_avoidance'])} | {_fmt(p['annual_gross_benefit'])} | "
                     f"{_fmt(p['annual_recurring_cost'])} | {_fmt(p['net_annual_benefit'])} | "
                     f"{_fmt(p['implementation_cost'])} | {_fmt(p['portfolio_roi_pct'])} |")
    lines += ["", "## Output checks", "", "| Check | Status | Affected |", "|---|---|---:|"]
    lines += [f"| {c['check_id']} | {c['status']} | {c['affected_count']} |" for c in summary["checks"]]
    return "\n".join(lines) + "\n"
