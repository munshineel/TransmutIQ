"""Stage 4 orchestration: measured evidence -> scores -> business case -> SQL Gold -> checks -> exports.

Steps (each timed and recorded in the run summary):

 1. load and validate the configuration (weights sum to 100 %, pool shares <= 100 %, ...)
 2. open the DuckDB warehouse and check that the Stage 2 and Stage 3 tables exist
 3. build ``gold.automation_metric_library`` (``sql/prioritization/01_metric_library.sql``)
 4. Python: effort pools, financial results for every scenario, dimension inputs, scores,
    weight and financial sensitivity; written to the staging schema ``prioritization``
 5. build the remaining Stage 4 Gold datasets (``sql/prioritization/02_*.sql`` onwards): ranking,
    tiers, recommendations, ROI comparison, payback, portfolio totals, assumptions, sensitivity
 6. technical output checks (grain, formula identities, rank consistency, no labels, portable types)
 7. export CSV / Parquet / Power BI CSV with read-back verification, manifest, Power BI model,
    dashboard specification, JSON summary and Markdown report

Re-running replaces every Stage 4 table and export (nothing accumulates); the same inputs and
configuration give identical tables. Ground-truth labels are never read.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd

from transmutiq.config.data_access import LABEL_NAME_FRAGMENTS
from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import Settings, get_settings
from transmutiq.data_platform.database import Database, DataPlatformError, open_database, sql_files
from transmutiq.data_platform.gold import LABEL_MARKERS, GoldDataset, parse_gold_datasets
from transmutiq.prioritization import evidence, financials, scoring
from transmutiq.prioritization.config import DIMENSIONS, PrioritizationConfig, load_config

logger = get_logger(__name__)
R = TypeVar("R")

STAGING_SCHEMA = "prioritization"
METRIC_SQL = "01_metric_library.sql"
DISCLAIMER = ("All data describes the fictional NordWerk GmbH and is synthetic. Scores and financial figures are "
              "model estimates from measured synthetic volumes and documented assumptions; they are not achieved "
              "savings and not a real company's ROI.")


class PrioritizationError(DataPlatformError):
    """Stage 4 failed (message explains why)."""


@dataclass
class PrioritizationOptions:
    config_path: Path | None = None
    config: PrioritizationConfig | None = None   # takes precedence over config_path (tests)
    db_path: Path | None = None
    sql_dir: Path | None = None
    output_dir: Path | None = None               # default: <project>/exports
    skip_exports: bool = False


@dataclass
class PrioritizationRunResult:
    run_id: str
    started_at: str
    status: str = "running"
    database_path: str | None = None
    output_dir: str | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    exported_files: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"


# column name -> DuckDB type for every staging table (explicit, so schemas never drift with the data)
STAGING_SCHEMAS: dict[str, list[tuple[str, str]]] = {
    "opportunity_catalogue": [
        ("opportunity_id", "VARCHAR"), ("opportunity_name", "VARCHAR"), ("description", "VARCHAR"),
        ("automation_approach", "VARCHAR"), ("implemented_in_stage", "VARCHAR"), ("enabled", "BOOLEAN"),
        ("volume_metric", "VARCHAR"), ("error_metric", "VARCHAR"), ("rework_metric", "VARCHAR"),
        ("standardization_metric", "VARCHAR"), ("bottleneck_items", "VARCHAR"), ("pool_claims", "VARCHAR"),
        ("automation_share", "DOUBLE"), ("automation_feasibility", "DOUBLE"), ("feasibility_confidence", "VARCHAR"),
        ("implementation_complexity", "DOUBLE"), ("implementation_cost", "DOUBLE"), ("annual_recurring_cost", "DOUBLE"),
        ("currency", "VARCHAR"), ("assumption_notes", "VARCHAR")],
    "dimension_scores": [
        ("opportunity_id", "VARCHAR"), ("dimension", "VARCHAR"), ("dimension_order", "INTEGER"),
        ("raw_value", "DOUBLE"), ("unit", "VARCHAR"), ("evidence_type", "VARCHAR"), ("evidence_source", "VARCHAR"),
        ("evidence_note", "VARCHAR"), ("normalization_method", "VARCHAR"), ("direction", "VARCHAR"),
        ("normalized_score", "DOUBLE"), ("applied_score", "DOUBLE"), ("imputed", "BOOLEAN"),
        ("weight_pct", "DOUBLE"), ("effective_weight_pct", "DOUBLE"), ("weighted_contribution", "DOUBLE")],
    "opportunity_scores": [
        ("opportunity_id", "VARCHAR"), ("priority_score", "DOUBLE"), ("score_coverage", "DOUBLE"),
        ("evidence_quality", "DOUBLE"), ("evidence_confidence", "VARCHAR"), ("missing_dimensions", "VARCHAR"),
        ("measured_dimension_count", "INTEGER"), ("derived_dimension_count", "INTEGER"),
        ("estimated_dimension_count", "INTEGER"), ("missing_dimension_count", "INTEGER")],
    "financial_results": [
        ("opportunity_id", "VARCHAR"), ("scenario", "VARCHAR"), ("currency", "VARCHAR"),
        ("monthly_transaction_volume", "DOUBLE"), ("current_manual_hours_per_month", "DOUBLE"),
        ("automated_hours_per_month", "DOUBLE"), ("monthly_hours_saved", "DOUBLE"), ("annual_hours_saved", "DOUBLE"),
        ("capacity_released_fte", "DOUBLE"), ("potential_cost_avoidance", "DOUBLE"),
        ("annual_gross_benefit", "DOUBLE"), ("annual_recurring_cost", "DOUBLE"), ("net_annual_benefit", "DOUBLE"),
        ("implementation_cost", "DOUBLE"), ("first_year_net_benefit", "DOUBLE"), ("horizon_years", "INTEGER"),
        ("horizon_net_benefit", "DOUBLE"), ("roi_pct", "DOUBLE"), ("roi_status", "VARCHAR"),
        ("payback_months", "DOUBLE"), ("payback_status", "VARCHAR"),
        ("max_implementation_cost_within_horizon", "DOUBLE"), ("break_even_volume_multiplier", "DOUBLE"),
        ("break_even_monthly_volume", "DOUBLE"), ("automation_share_configured", "DOUBLE"),
        ("automation_share_effective", "DOUBLE"), ("feasibility_confidence", "VARCHAR"),
        ("hourly_labour_cost", "DOUBLE"), ("realizable_savings_factor", "DOUBLE"),
        ("calculation_status", "VARCHAR"), ("notes", "VARCHAR")],
    "pool_allocation": [
        ("pool_id", "VARCHAR"), ("pool_name", "VARCHAR"), ("description", "VARCHAR"), ("volume_metric", "VARCHAR"),
        ("volume_per_month", "DOUBLE"), ("minutes_per_unit", "DOUBLE"), ("minutes_basis", "VARCHAR"),
        ("baseline_hours_per_month", "DOUBLE"), ("claimed_share", "DOUBLE"), ("unclaimed_share", "DOUBLE"),
        ("claimed_hours_per_month", "DOUBLE"), ("claiming_opportunities", "VARCHAR"), ("missing_reason", "VARCHAR")],
    "assumptions": [
        ("assumption_id", "VARCHAR"), ("category", "VARCHAR"), ("opportunity_id", "VARCHAR"),
        ("parameter", "VARCHAR"), ("value_numeric", "DOUBLE"), ("value_text", "VARCHAR"), ("unit", "VARCHAR"),
        ("evidence_type", "VARCHAR"), ("basis", "VARCHAR")],
    "weight_sensitivity": [
        ("weight_scenario", "VARCHAR"), ("description", "VARCHAR"), ("dimension", "VARCHAR"),
        ("weight_delta_pct", "DOUBLE"), ("opportunity_id", "VARCHAR"), ("priority_score", "DOUBLE"),
        ("priority_rank", "INTEGER"), ("baseline_score", "DOUBLE"), ("baseline_rank", "INTEGER"),
        ("rank_change", "INTEGER")],
    "financial_sensitivity": [
        ("opportunity_id", "VARCHAR"), ("driver", "VARCHAR"), ("driver_label", "VARCHAR"), ("direction", "VARCHAR"),
        ("factor", "DOUBLE"), ("net_annual_benefit", "DOUBLE"), ("base_net_annual_benefit", "DOUBLE"),
        ("net_annual_benefit_change", "DOUBLE"), ("roi_pct", "DOUBLE"), ("base_roi_pct", "DOUBLE"),
        ("roi_pct_change", "DOUBLE"), ("payback_months", "DOUBLE"), ("payback_status", "VARCHAR"),
        ("currency", "VARCHAR")],
}

RUNS_DDL = f"""
CREATE TABLE IF NOT EXISTS {STAGING_SCHEMA}.runs (
    run_id VARCHAR NOT NULL, started_at TIMESTAMP NOT NULL, finished_at TIMESTAMP, status VARCHAR NOT NULL,
    config_sha256 VARCHAR, opportunities INTEGER, error VARCHAR
)"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def write_frame(db: Database, table: str, rows: list[dict[str, Any]]) -> None:
    """Replace ``prioritization.<table>`` with ``rows`` using the declared column types."""
    schema = STAGING_SCHEMAS[table]
    cols = [c for c, _ in schema]
    # empty strings become NULL so CSV exports (empty field = null) read back identically
    frame = pd.DataFrame([{c: (None if r.get(c) == "" else r.get(c)) for c in cols} for r in rows],
                         columns=cols).astype(object)
    frame = frame.where(pd.notna(frame), None)
    select = ", ".join(f'CAST("{c}" AS {t}) AS "{c}"' for c, t in schema)
    db.con.register("stage4_frame", frame)
    try:
        db.execute(f"CREATE OR REPLACE TABLE {STAGING_SCHEMA}.{table} AS SELECT {select} FROM stage4_frame")
    finally:
        db.con.unregister("stage4_frame")


def assumption_rows(config: PrioritizationConfig) -> list[dict[str, Any]]:
    """Every configured (non-measured) input, with its basis, as one long table."""
    rows: list[dict[str, Any]] = []

    def add(aid: str, category: str, parameter: str, value: Any, unit: str, basis: str,
            opp: str | None = None, evidence: str = "assumption") -> None:
        numeric = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        rows.append({"assumption_id": aid, "category": category, "opportunity_id": opp, "parameter": parameter,
                     "value_numeric": numeric, "value_text": None if numeric is not None else
                     (None if value is None else str(value)), "unit": unit, "evidence_type": evidence,
                     "basis": basis})

    for dim in DIMENSIONS:
        add(f"W-{dim.value}", "weight", dim.value, config.weights.weights[dim], "percent",
            "Configured scoring weight (all weights non-negative, sum 100 %).", evidence="configuration")
        rule = config.normalization[dim]
        text = f"{rule.method}, {rule.direction}" + (f", bounds {rule.lower:g}-{rule.upper:g}"
                                                      if rule.method == "fixed" else f", tie score {rule.tie_score:g}")
        add(f"N-{dim.value}", "normalization", dim.value, text, "", "Normalisation to the common 0-100 scale.",
            evidence="configuration")
    add("S-missing-policy", "scoring", "missing_policy", config.missing_policy, "",
        "renormalize: missing dimensions are excluded and the remaining weights rescaled to 100 %.",
        evidence="configuration")
    add("S-confidence-high", "scoring", "evidence_quality_high_threshold", config.confidence_thresholds[0], "ratio",
        "Evidence quality at or above this is 'high' confidence.", evidence="configuration")
    add("S-confidence-medium", "scoring", "evidence_quality_medium_threshold", config.confidence_thresholds[1],
        "ratio", "Evidence quality at or above this (and below high) is 'medium'.", evidence="configuration")
    add("S-tier-a", "recommendation", "tier_a_min_score", config.recommendation.tier_a_min_score, "score",
        "Priority score at or above this is tier A.", evidence="configuration")
    add("S-tier-b", "recommendation", "tier_b_min_score", config.recommendation.tier_b_min_score, "score",
        "Priority score at or above this (and below tier A) is tier B.", evidence="configuration")
    fin = config.financial
    add("F-hourly-cost", "financial", "hourly_labour_cost", fin.hourly_labour_cost, f"{fin.currency}/hour",
        fin.hourly_labour_cost_basis)
    add("F-realizable", "financial", "realizable_savings_factor", fin.realizable_savings_factor, "ratio",
        "Share of released capacity assumed to become cash savings (base scenario); the rest is capacity only.")
    add("F-fte-hours", "financial", "productive_hours_per_fte", fin.productive_hours_per_fte, "hours/year",
        "Converts released hours into full-time-equivalent capacity.")
    add("F-horizon", "financial", "payback_horizon_months", fin.payback_horizon_months, "months",
        "Payback within this horizon is 'within_horizon'; also the horizon of the break-even analysis.")
    add("F-years", "financial", "analysis_horizon_years", fin.analysis_horizon_years, "years",
        "Horizon of the cumulative net benefit column.")
    for s in config.scenarios:
        base = f"Scenario '{s.name}': {s.description}"
        add(f"SC-{s.name}-minutes", "scenario", "minutes_multiplier", s.minutes_multiplier, "x", base, )
        add(f"SC-{s.name}-automation", "scenario", "automation_share_multiplier", s.automation_share_multiplier,
            "x", base)
        add(f"SC-{s.name}-max-share", "scenario", "max_automation_share", s.max_automation_share, "ratio", base)
        add(f"SC-{s.name}-realizable", "scenario", "realizable_savings_factor",
            fin.realizable_savings_factor if s.realizable_savings_factor is None else s.realizable_savings_factor,
            "ratio", base)
        add(f"SC-{s.name}-impl", "scenario", "implementation_cost_multiplier", s.implementation_cost_multiplier,
            "x", base)
        add(f"SC-{s.name}-recurring", "scenario", "recurring_cost_multiplier", s.recurring_cost_multiplier, "x", base)
        add(f"SC-{s.name}-hourly", "scenario", "hourly_labour_cost_multiplier", s.hourly_labour_cost_multiplier,
            "x", base)
        for level, value in s.confidence_adjustment.items():
            add(f"SC-{s.name}-conf-{level}", "scenario", f"confidence_adjustment_{level}", value, "x",
                f"{base} Automation-share adjustment for {level} feasibility confidence.")
    for p in config.pools:
        add(f"P-{p.pool_id}-minutes", "effort_pool", f"{p.pool_id}.minutes_per_unit", p.minutes_per_unit,
            "minutes/unit", p.minutes_basis)
    for o in config.opportunities:
        oid = o.opportunity_id
        for c in o.pool_claims:
            if c.share is not None:
                add(f"O-{oid}-{c.pool_id}-share", "pool_claim", f"{c.pool_id}.share", c.share, "ratio", c.basis, oid)
            else:
                add(f"O-{oid}-{c.pool_id}-share", "pool_claim", f"{c.pool_id}.share_metric", c.share_metric, "",
                    c.basis, oid, evidence="measured")
        add(f"O-{oid}-automation-share", "opportunity", "automation_share", o.automation_share, "ratio",
            o.assumption_notes, oid)
        add(f"O-{oid}-feasibility", "opportunity", "automation_feasibility", o.automation_feasibility, "1-5",
            f"Expert estimate ({o.feasibility_confidence} confidence). {o.automation_approach}", oid)
        add(f"O-{oid}-complexity", "opportunity", "implementation_complexity", o.implementation_complexity, "1-5",
            "Expert estimate of build complexity (1 simple - 5 very complex).", oid)
        add(f"O-{oid}-impl-cost", "opportunity", "implementation_cost", o.implementation_cost_eur, fin.currency,
            "Illustrative one-off planning cost (internal and external effort); not a quote.", oid)
        add(f"O-{oid}-recurring-cost", "opportunity", "annual_recurring_cost", o.recurring_cost_eur_per_year,
            f"{fin.currency}/year", "Illustrative annual run cost (licences, API usage, maintenance); not a quote.", oid)
    return rows


def catalogue_rows(config: PrioritizationConfig) -> list[dict[str, Any]]:
    return [{
        "opportunity_id": o.opportunity_id, "opportunity_name": o.name, "description": o.description,
        "automation_approach": o.automation_approach, "implemented_in_stage": o.implemented_in_stage,
        "enabled": o.enabled, "volume_metric": o.volume_metric, "error_metric": o.error_metric,
        "rework_metric": o.rework_metric, "standardization_metric": o.standardization_metric,
        "bottleneck_items": "; ".join(o.bottleneck_items),
        "pool_claims": "; ".join(f"{c.pool_id}={c.share if c.share is not None else c.share_metric}"
                                 for c in o.pool_claims),
        "automation_share": o.automation_share, "automation_feasibility": o.automation_feasibility,
        "feasibility_confidence": o.feasibility_confidence, "implementation_complexity": o.implementation_complexity,
        "implementation_cost": o.implementation_cost_eur, "annual_recurring_cost": o.recurring_cost_eur_per_year,
        "currency": config.financial.currency, "assumption_notes": o.assumption_notes,
    } for o in config.opportunities]


def dimension_rows(config: PrioritizationConfig, scores: list[scoring.OpportunityScore]) -> list[dict[str, Any]]:
    rows = []
    for s in scores:
        for order, d in enumerate(s.dimensions, start=1):
            rule = config.normalization[d.dimension]
            rows.append({
                "opportunity_id": s.opportunity_id, "dimension": d.dimension.value, "dimension_order": order,
                "raw_value": d.raw.value, "unit": d.raw.unit, "evidence_type": d.raw.evidence.value,
                "evidence_source": d.raw.source, "evidence_note": d.raw.note,
                "normalization_method": rule.method, "direction": rule.direction,
                "normalized_score": d.normalized, "applied_score": d.applied, "imputed": d.imputed,
                "weight_pct": d.weight_pct, "effective_weight_pct": d.effective_weight_pct,
                "weighted_contribution": d.contribution,
            })
    return rows


def score_rows(scores: list[scoring.OpportunityScore]) -> list[dict[str, Any]]:
    rows = []
    for s in scores:
        kinds = [d.raw.evidence.value for d in s.dimensions]
        rows.append({
            "opportunity_id": s.opportunity_id, "priority_score": s.priority_score, "score_coverage": s.score_coverage,
            "evidence_quality": s.evidence_quality, "evidence_confidence": s.confidence,
            "missing_dimensions": ", ".join(s.missing_dimensions) or None,
            "measured_dimension_count": kinds.count("measured"), "derived_dimension_count": kinds.count("derived"),
            "estimated_dimension_count": kinds.count("estimated"), "missing_dimension_count": kinds.count("missing"),
        })
    return rows


@dataclass
class ModelResult:
    """Everything Stage 4 computes in Python (pure: no database writes)."""

    metrics: dict[str, float | None]
    pools: list[dict[str, Any]]
    financial: list[financials.FinancialResult]
    raw: dict[str, Any]
    scores: list[scoring.OpportunityScore]
    ranks: dict[str, int]
    weight_sensitivity: list[dict[str, Any]]
    financial_sensitivity: list[dict[str, Any]]


def compute_model(config: PrioritizationConfig, metrics: dict[str, float | None],
                  bottlenecks: dict[str, evidence.Bottleneck]) -> ModelResult:
    pools = financials.pool_allocation(config, metrics)           # raises DoubleCountingError
    results = financials.run_scenarios(config, metrics)
    base = {r.opportunity_id: r for r in results if r.scenario == "base"}
    raw = evidence.build_raw_dimensions(config, metrics, bottlenecks, base)
    scores = scoring.score_opportunities(raw, config)
    return ModelResult(metrics=metrics, pools=pools, financial=results, raw=raw, scores=scores,
                       ranks=scoring.rank(scores), weight_sensitivity=scoring.weight_sensitivity(raw, config),
                       financial_sensitivity=financials.financial_sensitivity(config, metrics))


# ---------------------------------------------------------------------------------------------------
# output checks
# ---------------------------------------------------------------------------------------------------
def _grain(table: str, keys: str) -> tuple[str, str, str]:
    return (f"gold.{table}.grain", f"Exactly one row per {keys}",
            f"SELECT concat_ws('|', {keys}) FROM gold.{table} GROUP BY {keys} HAVING count(*) > 1")


def output_checks() -> list[tuple[str, str, str]]:
    labels = ", ".join(f"'{m}'" for m in sorted(LABEL_MARKERS))
    fragments = " OR ".join(f"lower(table_name) LIKE '%{f}%'" for f in LABEL_NAME_FRAGMENTS)
    return [
        _grain("automation_metric_library", "metric_key"),
        _grain("automation_opportunity_scores", "opportunity_id, dimension"),
        _grain("automation_backlog", "opportunity_id"),
        _grain("automation_financial_estimates", "opportunity_id"),
        _grain("automation_scenario_analysis", "opportunity_id, scenario"),
        _grain("automation_roi_comparison", "opportunity_id"),
        _grain("automation_payback_analysis", "opportunity_id, scenario"),
        _grain("automation_feasibility_assessment", "opportunity_id"),
        _grain("automation_scoring_assumptions", "assumption_id"),
        _grain("automation_effort_pool_allocation", "pool_id"),
        _grain("automation_portfolio_summary", "scenario"),
        _grain("automation_weight_sensitivity", "weight_scenario, opportunity_id"),
        _grain("automation_financial_sensitivity", "opportunity_id, driver, direction"),
        ("gold.automation_opportunity_scores.nine_dimensions", "Every scored opportunity has all nine dimensions",
         "SELECT opportunity_id FROM gold.automation_opportunity_scores GROUP BY opportunity_id HAVING count(*) <> 9"),
        ("gold.automation_scoring_assumptions.weights_sum_100", "Configured weights are non-negative and sum to 100",
         "SELECT 'sum=' || sum(value_numeric) FROM gold.automation_scoring_assumptions WHERE category = 'weight' "
         "HAVING abs(sum(value_numeric) - 100) > 1e-6 OR min(value_numeric) < 0"),
        ("gold.automation_opportunity_scores.scores_in_range", "Normalised and applied scores lie in [0, 100]",
         "SELECT opportunity_id || '/' || dimension FROM gold.automation_opportunity_scores "
         "WHERE normalized_score NOT BETWEEN 0 AND 100 OR applied_score NOT BETWEEN 0 AND 100"),
        ("gold.automation_opportunity_scores.contributions_sum_to_score",
         "Weighted contributions add up to the priority score",
         "SELECT s.opportunity_id FROM gold.automation_opportunity_scores s JOIN gold.automation_backlog b "
         "USING (opportunity_id) GROUP BY s.opportunity_id, b.priority_score "
         "HAVING abs(sum(s.weighted_contribution) - b.priority_score) > 0.001"),
        ("gold.automation_backlog.rank_consistent_with_score", "A higher priority score never has a worse rank",
         "SELECT a.opportunity_id || ' vs ' || b.opportunity_id FROM gold.automation_backlog a "
         "JOIN gold.automation_backlog b ON a.priority_score > b.priority_score AND a.priority_rank >= b.priority_rank"),
        ("gold.automation_backlog.ranks_contiguous", "Ranks start at 1 and the best score has rank 1",
         "SELECT 'min rank ' || min(priority_rank) FROM gold.automation_backlog HAVING min(priority_rank) <> 1"),
        ("gold.automation_effort_pool_allocation.no_double_counting", "Claimed shares of every pool are <= 100 %",
         "SELECT pool_id FROM gold.automation_effort_pool_allocation WHERE claimed_share > 1.000001"),
        ("gold.automation_scenario_analysis.net_benefit_identity", "Net annual benefit = gross benefit - recurring cost",
         "SELECT opportunity_id || '/' || scenario FROM gold.automation_scenario_analysis "
         "WHERE abs(net_annual_benefit - (annual_gross_benefit - annual_recurring_cost)) > 0.011"),
        ("gold.automation_scenario_analysis.roi_formula",
         "ROI = (gross - recurring - implementation) / implementation x 100",
         "SELECT opportunity_id || '/' || scenario FROM gold.automation_scenario_analysis WHERE implementation_cost > 0 "
         "AND abs(roi_pct - (annual_gross_benefit - annual_recurring_cost - implementation_cost) "
         "/ implementation_cost * 100) > 0.02"),
        ("gold.automation_scenario_analysis.payback_formula",
         "Payback = implementation / (net annual benefit / 12) when net > 0, else no payback",
         "SELECT opportunity_id || '/' || scenario FROM gold.automation_scenario_analysis WHERE "
         "(net_annual_benefit > 0 AND implementation_cost > 0 AND abs(payback_months - implementation_cost / "
         "(net_annual_benefit / 12)) > 0.02) OR (net_annual_benefit <= 0 AND payback_months IS NOT NULL)"),
        ("gold.automation_scenario_analysis.benefit_layers_ordered",
         "Realizable savings <= potential cost avoidance (capacity is not cash)",
         "SELECT opportunity_id || '/' || scenario FROM gold.automation_scenario_analysis "
         "WHERE annual_gross_benefit > potential_cost_avoidance + 0.01"),
        ("gold.automation_portfolio_summary.reconciles", "Portfolio totals equal the sum of opportunities",
         "SELECT p.scenario FROM gold.automation_portfolio_summary p JOIN (SELECT scenario, sum(annual_gross_benefit) g, "
         "sum(implementation_cost) i FROM gold.automation_scenario_analysis GROUP BY scenario) s USING (scenario) "
         "WHERE abs(p.annual_gross_benefit - s.g) > 0.05 OR abs(p.implementation_cost - s.i) > 0.05"),
        ("stage4.no_label_columns", "No Stage 4 table carries a ground-truth label column or name",
         "SELECT table_schema || '.' || table_name || '.' || column_name FROM information_schema.columns "
         f"WHERE (table_schema = '{STAGING_SCHEMA}' OR (table_schema = 'gold' AND table_name LIKE 'automation_%')) "
         f"AND lower(column_name) IN ({labels}) "
         "UNION ALL SELECT table_schema || '.' || table_name FROM information_schema.tables "
         f"WHERE table_schema = '{STAGING_SCHEMA}' AND ({fragments})"),
        ("stage4.portable_column_types", "Stage 4 Gold columns use Parquet / Power BI friendly types",
         "SELECT table_name || '.' || column_name || ' ' || data_type FROM information_schema.columns "
         "WHERE table_schema = 'gold' AND table_name LIKE 'automation_%' AND (data_type IN ('HUGEINT', 'UHUGEINT', "
         "'INTERVAL') OR data_type LIKE '%[]' OR data_type LIKE 'STRUCT%' OR data_type LIKE 'MAP%')"),
    ]


def run_checks(db: Database) -> list[dict[str, Any]]:
    out = []
    for check_id, description, sql in output_checks():
        rows = db.fetchall(sql)
        out.append({"check_id": check_id, "description": description, "status": "pass" if not rows else "fail",
                    "affected_count": len(rows), "sample": [str(r[0]) for r in rows[:5]]})
    return out


# ---------------------------------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------------------------------
class PrioritizationPipeline:
    def __init__(self, options: PrioritizationOptions | None = None, settings: Settings | None = None) -> None:
        self.options = options or PrioritizationOptions()
        self.settings = settings or get_settings()
        s = self.settings
        self.db_path = Path(self.options.db_path) if self.options.db_path else s.database_path
        self.sql_dir = (Path(self.options.sql_dir) if self.options.sql_dir else s.sql_dir) / "prioritization"
        self.output_dir = Path(self.options.output_dir) if self.options.output_dir else s.exports_dir
        self.result = PrioritizationRunResult(run_id=uuid.uuid4().hex, started_at=_utc_now().isoformat(),
                                              database_path=str(self.db_path), output_dir=str(self.output_dir))

    def _step(self, name: str, func: Callable[[], R], detail: Callable[[R], str] | None = None) -> R:
        started = time.perf_counter()
        logger.info("prioritization step %s ...", name)
        try:
            value = func()
        except Exception as exc:
            self.result.steps.append({"step": name, "status": "failed",
                                      "seconds": round(time.perf_counter() - started, 2),
                                      "detail": f"{type(exc).__name__}: {exc}"})
            raise
        self.result.steps.append({"step": name, "status": "success",
                                  "seconds": round(time.perf_counter() - started, 2),
                                  "detail": detail(value) if detail else ""})
        return value

    def _config(self) -> PrioritizationConfig:
        return self.options.config if self.options.config is not None else load_config(self.options.config_path)

    def run(self) -> PrioritizationRunResult:
        res = self.result
        try:
            config = self._step("load_config", self._config,
                                lambda c: f"{len(c.enabled_opportunities)} opportunities, {len(c.pools)} pools, "
                                          f"{len(c.scenarios)} scenarios")
            if not self.db_path.is_file():
                raise PrioritizationError(f"warehouse not found: {self.db_path} (run python scripts/"
                                          "run_data_pipeline.py --full-refresh, then run_process_discovery.py --mock)")
            with open_database(self.db_path) as db:
                self._step("check_sources", lambda: evidence.require_sources(db))
                db.execute(f"CREATE SCHEMA IF NOT EXISTS {STAGING_SCHEMA}")
                db.execute(RUNS_DDL)
                db.execute(f"INSERT INTO {STAGING_SCHEMA}.runs VALUES (?, ?, NULL, 'running', ?, ?, NULL)",
                           [res.run_id, res.started_at, config_sha256(config), len(config.enabled_opportunities)])
                self._step("build_metric_library", lambda: db.execute_sql_file(self.sql_dir / METRIC_SQL),
                           lambda _: f"{db.row_count('gold', 'automation_metric_library')} measured metrics")
                metrics = evidence.load_metrics(db)
                bottlenecks = evidence.load_bottlenecks(db)
                model = self._step("score_and_business_case", lambda: compute_model(config, metrics, bottlenecks),
                                   lambda m: f"{len(m.scores)} opportunities scored, {len(m.financial)} scenario rows")
                self._step("write_staging", lambda: self._write_staging(db, config, model),
                           lambda _: f"{len(STAGING_SCHEMAS)} staging tables in schema {STAGING_SCHEMA}")
                datasets = self._step("build_gold", lambda: self._run_gold_sql(db, config),
                                      lambda d: f"{len(d)} Stage 4 Gold datasets")
                checks = self._step("check_outputs", lambda: run_checks(db),
                                    lambda c: f"{sum(x['status'] == 'fail' for x in c)} failed of {len(c)}")
                failed = [c["check_id"] for c in checks if c["status"] == "fail"]
                if failed:
                    raise PrioritizationError(f"Stage 4 output checks failed: {failed}")
                res.summary = self._step("summarize", lambda: build_summary(db, config, model, datasets, checks),
                                         lambda s: f"top opportunity {s['ranking'][0]['opportunity_id']}")
                if not self.options.skip_exports:
                    from transmutiq.prioritization.exports import export_prioritization  # noqa: PLC0415

                    files = self._step("export", lambda: export_prioritization(
                        db, datasets, self.output_dir, self.settings.project_root, res.run_id, res.summary),
                        lambda f: f"{len(f)} files")
                    res.exported_files = [str(f) for f in files]
                res.status = "success"
                db.execute(f"UPDATE {STAGING_SCHEMA}.runs SET status = 'success', finished_at = ? WHERE run_id = ?",
                           [_utc_now(), res.run_id])
        except Exception as exc:  # noqa: BLE001 - reported in the result
            res.status = "failed"
            res.error = f"{type(exc).__name__}: {exc}"
            logger.error("Stage 4 prioritisation failed: %s", res.error)
        return res

    def _write_staging(self, db: Database, config: PrioritizationConfig, model: ModelResult) -> None:
        with db.transaction():
            write_frame(db, "opportunity_catalogue", catalogue_rows(config))
            write_frame(db, "dimension_scores", dimension_rows(config, model.scores))
            write_frame(db, "opportunity_scores", score_rows(model.scores))
            write_frame(db, "financial_results", [r.as_dict() for r in model.financial])
            write_frame(db, "pool_allocation", model.pools)
            write_frame(db, "assumptions", assumption_rows(config))
            write_frame(db, "weight_sensitivity", model.weight_sensitivity)
            write_frame(db, "financial_sensitivity", model.financial_sensitivity)

    def _run_gold_sql(self, db: Database, config: PrioritizationConfig) -> list[GoldDataset]:
        db.set_variables({
            "tier_a_min_score": float(config.recommendation.tier_a_min_score),
            "tier_b_min_score": float(config.recommendation.tier_b_min_score),
            "payback_horizon_months": float(config.financial.payback_horizon_months),
        })
        for path in sql_files(self.sql_dir):
            if path.name == METRIC_SQL:
                continue
            logger.info("prioritization: executing %s", path.name)
            db.execute_sql_file(path)
        datasets = parse_gold_datasets(self.sql_dir)
        missing = [d.table for d in datasets if not db.table_exists("gold", d.name)]
        if missing:
            raise PrioritizationError(f"Stage 4 SQL declared datasets that were not created: {missing}")
        return datasets


def config_sha256(config: PrioritizationConfig) -> str:
    return hashlib.sha256(config.to_json().encode("utf-8")).hexdigest()


def build_summary(db: Database, config: PrioritizationConfig, model: ModelResult, datasets: list[GoldDataset],
                  checks: list[dict[str, Any]]) -> dict[str, Any]:
    def rows(sql: str) -> list[dict[str, Any]]:
        cur = db.execute(sql)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    ranking = rows("SELECT priority_rank, opportunity_id, opportunity_name, priority_score, priority_tier, "
                   "evidence_confidence, feasibility_confidence, current_manual_hours_per_month, annual_hours_saved, "
                   "annual_gross_benefit, annual_recurring_cost, net_annual_benefit, implementation_cost, roi_pct, "
                   "payback_months, payback_status, break_even_volume_multiplier, recommendation "
                   "FROM gold.automation_backlog ORDER BY priority_rank, opportunity_id")
    portfolio = rows("SELECT * FROM gold.automation_portfolio_summary ORDER BY scenario_order")
    scenarios = rows("SELECT opportunity_id, scenario, annual_hours_saved, annual_gross_benefit, net_annual_benefit, "
                     "implementation_cost, roi_pct, payback_months, payback_status FROM gold.automation_scenario_analysis "
                     "ORDER BY opportunity_id, scenario_order")
    pools = rows("SELECT pool_id, baseline_hours_per_month, claimed_share, claimed_hours_per_month "
                 "FROM gold.automation_effort_pool_allocation ORDER BY pool_id")
    stability = rows("SELECT opportunity_id, max(abs(rank_change)) AS max_rank_change, min(priority_rank) AS best_rank, "
                     "max(priority_rank) AS worst_rank FROM gold.automation_weight_sensitivity GROUP BY opportunity_id "
                     "ORDER BY opportunity_id")
    return {
        "disclaimer": DISCLAIMER,
        "config_sha256": config_sha256(config),
        "weights_pct": {d.value: w for d, w in config.weights.weights.items()},
        "missing_policy": config.missing_policy,
        "financial_assumptions": config.financial.model_dump(mode="json"),
        "scenarios": [s.model_dump(mode="json") for s in config.scenarios],
        "metrics_measured": len(model.metrics),
        "ranking": ranking,
        "portfolio": portfolio,
        "scenario_results": scenarios,
        "effort_pools": pools,
        "weight_rank_stability": stability,
        "gold_datasets": [{"table": d.table, "rows": db.row_count("gold", d.name), "grain": d.grain}
                          for d in datasets],
        "checks": checks,
    }


def run_prioritization(options: PrioritizationOptions | None = None,
                       settings: Settings | None = None) -> PrioritizationRunResult:
    return PrioritizationPipeline(options, settings).run()


def to_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n"
