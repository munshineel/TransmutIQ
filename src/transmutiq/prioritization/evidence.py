"""Read measured evidence from the warehouse and turn it into scoring-dimension inputs.

Sources (operational and analytical tables only; ground-truth labels are never read):

* ``gold.automation_metric_library`` - built by ``sql/prioritization/01_metric_library.sql``
* ``gold.process_bottlenecks``       - Stage 3 bottleneck indicators (``is_bottleneck`` rule, ADR-036)
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from transmutiq.data_platform.database import Database, DataPlatformError
from transmutiq.prioritization.config import Dimension, EvidenceType, Opportunity, PrioritizationConfig
from transmutiq.prioritization.financials import FinancialResult
from transmutiq.prioritization.scoring import RawValue

#: Tables Stage 4 needs: Stage 2 Gold and Stage 3 discovery outputs.
REQUIRED_TABLES: tuple[tuple[str, str, str], ...] = (
    ("gold", "fact_invoice", "Stage 2: run python scripts/run_data_pipeline.py --full-refresh"),
    ("gold", "invoice_exceptions", "Stage 2: run python scripts/run_data_pipeline.py --full-refresh"),
    ("silver", "invoice_validation", "Stage 2: run python scripts/run_data_pipeline.py --full-refresh"),
    ("gold", "process_event_log", "Stage 3: run python scripts/run_process_discovery.py --mock"),
    ("gold", "process_bottlenecks", "Stage 3: run python scripts/run_process_discovery.py --mock"),
)


class MissingSourceError(DataPlatformError):
    """A Stage 2 or Stage 3 table that Stage 4 needs does not exist."""


def require_sources(db: Database) -> None:
    missing = [(f"{s}.{t}", hint) for s, t, hint in REQUIRED_TABLES if not db.table_exists(s, t)]
    if missing:
        detail = "; ".join(f"{name} ({hint})" for name, hint in missing)
        raise MissingSourceError(f"Stage 4 needs these warehouse tables: {detail}")


@dataclass(frozen=True)
class Bottleneck:
    item: str
    scope: str
    is_bottleneck: bool
    affected_cases: int
    median_hours: float | None
    total_elapsed_case_hours: float | None


def load_metrics(db: Database) -> dict[str, float | None]:
    return {k: (None if v is None else float(v))
            for k, v in db.fetchall("SELECT metric_key, value FROM gold.automation_metric_library")}


def load_bottlenecks(db: Database) -> dict[str, Bottleneck]:
    rows = db.fetchall("SELECT item, scope, is_bottleneck, affected_cases, median_hours, total_elapsed_case_hours "
                       "FROM gold.process_bottlenecks")
    return {r[0]: Bottleneck(r[0], r[1], bool(r[2]), int(r[3] or 0), r[4], r[5]) for r in rows}


def bottleneck_severity(opp: Opportunity, bottlenecks: Mapping[str, Bottleneck], months: float | None
                        ) -> RawValue:
    """Elapsed case-hours per month in linked steps that Stage 3 flagged as bottlenecks (0 if none flagged)."""
    if not opp.bottleneck_items:
        return RawValue(None, EvidenceType.MISSING, "case-hours/month", "gold.process_bottlenecks",
                        "no process step linked to this opportunity")
    found = [bottlenecks[i] for i in opp.bottleneck_items if i in bottlenecks]
    if not found or not months:
        return RawValue(None, EvidenceType.MISSING, "case-hours/month", "gold.process_bottlenecks",
                        "linked process steps not found in the Stage 3 outputs")
    flagged = [b for b in found if b.is_bottleneck]
    value = sum(float(b.total_elapsed_case_hours or 0.0) for b in flagged) / months
    parts = [f"{b.item}: {'bottleneck' if b.is_bottleneck else 'not a bottleneck'} "
             f"({b.affected_cases} cases, median {b.median_hours} h)" for b in found]
    return RawValue(round(value, 4), EvidenceType.MEASURED, "case-hours/month", "gold.process_bottlenecks",
                    "; ".join(parts))


def _measured(metrics: Mapping[str, float | None], key: str | None, unit: str, what: str) -> RawValue:
    if key is None:
        return RawValue(None, EvidenceType.MISSING, unit, "", f"no measured {what} defined for this opportunity")
    value = metrics.get(key)
    if value is None:
        return RawValue(None, EvidenceType.MISSING, unit, f"gold.automation_metric_library:{key}",
                        f"metric {key} not available")
    return RawValue(float(value), EvidenceType.MEASURED, unit, f"gold.automation_metric_library:{key}", "")


def _estimated(value: float | None, unit: str, note: str) -> RawValue:
    if value is None:
        return RawValue(None, EvidenceType.MISSING, unit, "configuration", "not estimated")
    return RawValue(float(value), EvidenceType.ESTIMATED, unit, "configuration", note)


def build_raw_dimensions(config: PrioritizationConfig, metrics: Mapping[str, float | None],
                         bottlenecks: Mapping[str, Bottleneck],
                         base_results: Mapping[str, FinancialResult]) -> dict[str, dict[Dimension, RawValue]]:
    months = metrics.get("months_observed")
    out: dict[str, dict[Dimension, RawValue]] = {}
    for opp in config.enabled_opportunities:
        fin = base_results[opp.opportunity_id]
        hours = fin.current_manual_hours_per_month
        manual = (RawValue(None, EvidenceType.MISSING, "hours/month", "effort pools", fin.notes or "missing")
                  if hours is None else
                  RawValue(hours, EvidenceType.DERIVED, "hours/month", "effort pools (measured volume x assumed minutes)",
                           ", ".join(f"{c.pool_id}" for c in opp.pool_claims)))
        out[opp.opportunity_id] = {
            Dimension.TRANSACTION_VOLUME: _measured(metrics, opp.volume_metric, "transactions/month", "volume"),
            Dimension.MANUAL_PROCESSING_TIME: manual,
            Dimension.ERROR_RATE: _measured(metrics, opp.error_metric, "ratio", "error rate"),
            Dimension.REWORK_RATE: _measured(metrics, opp.rework_metric, "ratio", "rework rate"),
            Dimension.BOTTLENECK_SEVERITY: bottleneck_severity(opp, bottlenecks, months),
            Dimension.STANDARDIZATION: _measured(metrics, opp.standardization_metric, "ratio", "standardisation"),
            Dimension.AUTOMATION_FEASIBILITY: _estimated(opp.automation_feasibility, "1-5",
                                                         f"expert estimate, {opp.feasibility_confidence} confidence"),
            Dimension.IMPLEMENTATION_COMPLEXITY: _estimated(opp.implementation_complexity, "1-5", "expert estimate"),
            Dimension.IMPLEMENTATION_COST: _estimated(opp.implementation_cost_eur, config.financial.currency,
                                                      "planning assumption"),
        }
    return out


def metric_rows(db: Database) -> list[dict[str, Any]]:
    cols = [c for c, _ in db.columns("gold", "automation_metric_library")]
    return [dict(zip(cols, r)) for r in db.fetchall("SELECT * FROM gold.automation_metric_library ORDER BY metric_key")]
