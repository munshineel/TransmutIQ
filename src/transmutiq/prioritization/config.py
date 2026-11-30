"""Validated configuration of the Stage 4 prioritisation model.

Everything that is *not* measured from the warehouse lives here and is validated with
Pydantic: scoring weights, normalisation rules, the missing-metric policy, effort pools
(handling minutes per unit), the opportunity catalogue (pool claims, automation shares,
feasibility, complexity, costs), financial assumptions and scenarios.

The default values are in :mod:`transmutiq.prioritization.catalogue`. A JSON file with
the same structure (``python scripts/run_prioritization.py --write-default-config x.json``
writes one) replaces them, so the catalogue is configurable and extensible without code
changes: add an opportunity, re-weight a dimension, change an assumption, rerun.

Double-counting protection is a validation rule: the shares of one effort pool claimed by
all enabled opportunities may not exceed 100 % (assumed shares are checked here, shares
taken from measured metrics are checked again at run time in :mod:`financials`).
"""

from __future__ import annotations

import json
import math
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WEIGHT_TOLERANCE = 1e-6


class Dimension(str, Enum):
    """The nine scoring dimensions, in documentation order."""

    TRANSACTION_VOLUME = "transaction_volume"
    MANUAL_PROCESSING_TIME = "manual_processing_time"
    ERROR_RATE = "error_rate"
    REWORK_RATE = "rework_rate"
    BOTTLENECK_SEVERITY = "bottleneck_severity"
    STANDARDIZATION = "standardization"
    AUTOMATION_FEASIBILITY = "automation_feasibility"
    IMPLEMENTATION_COMPLEXITY = "implementation_complexity"
    IMPLEMENTATION_COST = "implementation_cost"


DIMENSIONS: tuple[Dimension, ...] = tuple(Dimension)


class EvidenceType(str, Enum):
    MEASURED = "measured"            # counted from the warehouse
    DERIVED = "derived"              # measured volumes combined with assumed handling minutes
    ESTIMATED = "estimated"          # expert / planning assumption from the configuration
    MISSING = "missing"              # no evidence; handled by the missing-metric policy


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NormalizationRule(_Strict):
    """How a raw dimension value becomes a 0-100 score.

    * ``minmax``      (x - min) / (max - min) across the evaluated opportunities
    * ``minmax_log``  the same on log10(1 + x) (dampens order-of-magnitude volume gaps)
    * ``fixed``       (x - lower) / (upper - lower), clipped to [0, 1] (natural bounds)

    ``lower_is_better`` inverts the result (100 - score). When all values are equal a
    min-max dimension cannot discriminate and every opportunity gets ``tie_score``.
    """

    method: Literal["minmax", "minmax_log", "fixed"]
    direction: Literal["higher_is_better", "lower_is_better"] = "higher_is_better"
    lower: float | None = None
    upper: float | None = None
    tie_score: float = Field(50.0, ge=0, le=100)

    @model_validator(mode="after")
    def _bounds(self) -> NormalizationRule:
        if self.method == "fixed":
            if self.lower is None or self.upper is None or not self.upper > self.lower:
                raise ValueError("fixed normalisation needs lower < upper")
        return self


class ScoringWeights(_Strict):
    """Weights in percent. Each is configured independently; together they must sum to 100."""

    weights: dict[Dimension, float]

    @field_validator("weights")
    @classmethod
    def _validate(cls, value: dict[Dimension, float]) -> dict[Dimension, float]:
        missing = [d.value for d in DIMENSIONS if d not in value]
        if missing:
            raise ValueError(f"weights missing for dimensions: {missing}")
        for dim, w in value.items():
            if not isinstance(w, (int, float)) or math.isnan(w) or math.isinf(w):
                raise ValueError(f"weight of {dim.value} is not a finite number")
            if w < 0:
                raise ValueError(f"weight of {dim.value} is negative ({w})")
        total = sum(value.values())
        if abs(total - 100.0) > WEIGHT_TOLERANCE:
            raise ValueError(f"weights must sum to 100 % (got {total:.6g})")
        return {d: float(value[d]) for d in DIMENSIONS}

    def fraction(self, dim: Dimension) -> float:
        return self.weights[dim] / 100.0


class EffortPool(_Strict):
    """A measured pool of manual work: volume (metric key) x assumed handling minutes per unit."""

    pool_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    name: str
    description: str
    volume_metric: str                       # key in gold.automation_metric_library (units per month)
    minutes_per_unit: float | None = Field(None, ge=0)   # assumption; None = missing labour estimate
    minutes_basis: str = ""                  # why this value


class PoolClaim(_Strict):
    """Share of an effort pool that an opportunity addresses (assumed, or a measured metric)."""

    pool_id: str
    share: float | None = Field(None, ge=0, le=1)        # assumed share
    share_metric: str | None = None                       # measured share (metric key, value in [0, 1])
    basis: str = ""

    @model_validator(mode="after")
    def _one_source(self) -> PoolClaim:
        if (self.share is None) == (self.share_metric is None):
            raise ValueError(f"claim on {self.pool_id}: give exactly one of share or share_metric")
        return self


class Opportunity(_Strict):
    """One automation opportunity of the catalogue."""

    opportunity_id: str = Field(pattern=r"^OPP-[0-9]{2,3}$")
    name: str
    description: str
    automation_approach: str
    implemented_in_stage: str                # roadmap stage that would build it (not Stage 4)
    enabled: bool = True
    # measured evidence (metric keys of gold.automation_metric_library; None = not measured)
    volume_metric: str | None
    error_metric: str | None = None
    rework_metric: str | None = None
    standardization_metric: str | None = None
    bottleneck_items: tuple[str, ...] = ()   # gold.process_bottlenecks.item values linked to the opportunity
    pool_claims: tuple[PoolClaim, ...] = ()
    # estimates (assumptions)
    automation_share: float | None = Field(None, ge=0, le=1)  # share of the claimed manual effort removed
    automation_feasibility: float | None = Field(None, ge=1, le=5)
    feasibility_confidence: Literal["high", "medium", "low"] = "medium"
    implementation_complexity: float | None = Field(None, ge=1, le=5)
    implementation_cost_eur: float | None = Field(None, ge=0)
    recurring_cost_eur_per_year: float | None = Field(None, ge=0)
    assumption_notes: str = ""


class FinancialAssumptions(_Strict):
    currency: str = "EUR"
    hourly_labour_cost: float | None = Field(..., ge=0)      # fully loaded AP cost per hour
    hourly_labour_cost_basis: str = ""
    realizable_savings_factor: float = Field(..., ge=0, le=1)
    months_per_year: int = 12
    productive_hours_per_fte: float = Field(1600.0, gt=0)    # converts released hours into FTE capacity
    payback_horizon_months: float = Field(36.0, gt=0)        # for "pays back within horizon" and break-even
    analysis_horizon_years: int = Field(3, ge=1, le=10)


class Scenario(_Strict):
    """Multipliers applied to the assumptions (measured volumes are never changed)."""

    name: Literal["conservative", "base", "optimistic"] | str
    description: str
    minutes_multiplier: float = Field(1.0, gt=0)
    automation_share_multiplier: float = Field(1.0, gt=0)
    max_automation_share: float = Field(0.95, gt=0, le=1)
    realizable_savings_factor: float | None = Field(None, ge=0, le=1)   # None = use the financial default
    implementation_cost_multiplier: float = Field(1.0, gt=0)
    recurring_cost_multiplier: float = Field(1.0, gt=0)
    hourly_labour_cost_multiplier: float = Field(1.0, gt=0)
    # risk adjustment of the automation share by feasibility confidence (uncertain feasibility)
    confidence_adjustment: dict[Literal["high", "medium", "low"], float] = Field(
        default_factory=lambda: {"high": 1.0, "medium": 1.0, "low": 1.0})

    @field_validator("confidence_adjustment")
    @classmethod
    def _adj(cls, value: dict[str, float]) -> dict[str, float]:
        for k in ("high", "medium", "low"):
            if k not in value:
                raise ValueError(f"confidence_adjustment needs a value for {k!r}")
            if not 0 <= value[k] <= 1.5:
                raise ValueError("confidence adjustments must be between 0 and 1.5")
        return value


class RecommendationRules(_Strict):
    tier_a_min_score: float = 60.0
    tier_b_min_score: float = 40.0


class PrioritizationConfig(_Strict):
    version: str = "1"
    weights: ScoringWeights
    normalization: dict[Dimension, NormalizationRule]
    missing_policy: Literal["renormalize", "neutral", "zero"] = "renormalize"
    neutral_score: float = Field(50.0, ge=0, le=100)
    weight_sensitivity_step: float = Field(5.0, gt=0, le=50)   # +/- percentage points per dimension
    financial_sensitivity_step: float = Field(0.2, gt=0, lt=1)  # +/- 20 % per financial driver
    confidence_thresholds: tuple[float, float] = (0.6, 0.4)      # measured-weight share for high / medium
    financial: FinancialAssumptions
    scenarios: tuple[Scenario, ...]
    pools: tuple[EffortPool, ...]
    opportunities: tuple[Opportunity, ...]
    recommendation: RecommendationRules = RecommendationRules()

    @model_validator(mode="after")
    def _consistency(self) -> PrioritizationConfig:
        missing = [d.value for d in DIMENSIONS if d not in self.normalization]
        if missing:
            raise ValueError(f"normalisation rules missing for: {missing}")
        ids = [o.opportunity_id for o in self.opportunities]
        if len(set(ids)) != len(ids):
            raise ValueError("opportunity ids must be unique")
        pool_ids = [p.pool_id for p in self.pools]
        if len(set(pool_ids)) != len(pool_ids):
            raise ValueError("pool ids must be unique")
        names = [s.name for s in self.scenarios]
        if len(set(names)) != len(names) or "base" not in names:
            raise ValueError("scenario names must be unique and include 'base'")
        if not any(o.enabled for o in self.opportunities):
            raise ValueError("at least one opportunity must be enabled")
        hi, med = self.confidence_thresholds
        if not 0 <= med <= hi <= 1:
            raise ValueError("confidence thresholds must satisfy 0 <= medium <= high <= 1")
        known = set(pool_ids)
        assumed: dict[str, float] = {}
        for opp in self.opportunities:
            claimed = [c.pool_id for c in opp.pool_claims]
            if len(set(claimed)) != len(claimed):
                raise ValueError(f"{opp.opportunity_id} claims the same pool twice")
            for c in opp.pool_claims:
                if c.pool_id not in known:
                    raise ValueError(f"{opp.opportunity_id} claims unknown pool {c.pool_id}")
                if opp.enabled and c.share is not None:
                    assumed[c.pool_id] = assumed.get(c.pool_id, 0.0) + c.share
        over = {p: round(s, 6) for p, s in assumed.items() if s > 1 + WEIGHT_TOLERANCE}
        if over:
            raise ValueError(f"double counting: assumed shares of these pools exceed 100 %: {over}")
        return self

    # -- helpers -------------------------------------------------------------------------------------
    @property
    def enabled_opportunities(self) -> tuple[Opportunity, ...]:
        return tuple(o for o in self.opportunities if o.enabled)

    def scenario(self, name: str) -> Scenario:
        for s in self.scenarios:
            if s.name == name:
                return s
        raise KeyError(name)

    def pool(self, pool_id: str) -> EffortPool:
        for p in self.pools:
            if p.pool_id == pool_id:
                return p
        raise KeyError(pool_id)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def load_config(path: Path | None = None) -> PrioritizationConfig:
    """Load a JSON configuration, or the default catalogue when ``path`` is None."""
    if path is None:
        from transmutiq.prioritization.catalogue import default_config  # noqa: PLC0415

        return default_config()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return PrioritizationConfig.model_validate(data)
