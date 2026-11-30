"""Helpers shared by the Stage 4 (prioritisation) tests."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from tests.stage2_support import ROOT, make_settings
from transmutiq.prioritization.catalogue import default_config
from transmutiq.prioritization.config import (
    Dimension,
    EffortPool,
    FinancialAssumptions,
    Opportunity,
    PoolClaim,
    PrioritizationConfig,
    Scenario,
)
from transmutiq.prioritization.pipeline import PrioritizationOptions, PrioritizationRunResult, run_prioritization


@dataclass
class PrioritizationRun:
    root: Path
    db_path: Path
    output_dir: Path
    result: PrioritizationRunResult

    def rows(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        con = duckdb.connect(str(self.db_path), read_only=True)
        try:
            return con.execute(sql, params or []).fetchall()
        finally:
            con.close()

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        return self.rows(sql, params)[0][0]


def run_stage4(db_path: Path, output_dir: Path | None, *, project_root: Path = ROOT,
               config: PrioritizationConfig | None = None, skip_exports: bool = False) -> PrioritizationRunResult:
    opts = PrioritizationOptions(config=config, db_path=db_path, output_dir=output_dir, sql_dir=ROOT / "sql",
                                 skip_exports=skip_exports)
    return run_prioritization(opts, make_settings(project_root))


def config_with(**updates: Any) -> PrioritizationConfig:
    """The default configuration with top-level fields replaced (re-validated)."""
    data = default_config().model_dump()
    data.update(updates)
    return PrioritizationConfig.model_validate(data)


def toy_config(*, minutes: float | None = 6.0, share: float | None = 0.5, impl: float | None = 1200.0,
               recurring: float | None = 120.0, confidence: str = "high", volume_metric: str | None = "vol",
               extra_opportunities: tuple[Opportunity, ...] = (), extra_claims: tuple[PoolClaim, ...] = (),
               scenarios: tuple[Scenario, ...] | None = None) -> PrioritizationConfig:
    """One pool (60 units/month), one opportunity: easy hand calculations."""
    base = default_config()
    opp = Opportunity(opportunity_id="OPP-01", name="Toy", description="toy", automation_approach="rules",
                      implemented_in_stage="test", volume_metric=volume_metric, error_metric="err",
                      rework_metric="rw", standardization_metric="std",
                      pool_claims=(PoolClaim(pool_id="P_A", share=1.0), *extra_claims),
                      automation_share=share, automation_feasibility=4, feasibility_confidence=confidence,
                      implementation_complexity=2, implementation_cost_eur=impl, recurring_cost_eur_per_year=recurring)
    return PrioritizationConfig(
        weights=base.weights, normalization=base.normalization,
        financial=FinancialAssumptions(hourly_labour_cost=40.0, realizable_savings_factor=0.5,
                                       payback_horizon_months=36.0),
        scenarios=scenarios or (Scenario(name="base", description="base"),),
        pools=(EffortPool(pool_id="P_A", name="A", description="a", volume_metric="units", minutes_per_unit=minutes),
               EffortPool(pool_id="P_B", name="B", description="b", volume_metric="units", minutes_per_unit=10.0)),
        opportunities=(opp, *extra_opportunities))


TOY_METRICS: dict[str, float | None] = {"units": 60.0, "vol": 100.0, "err": 0.1, "rw": 0.05, "std": 0.9,
                                        "months_observed": 12.0}

ALL_DIMS = tuple(Dimension)
