"""Weighted multi-criteria scoring: normalisation, missing-metric policy, ranking, weight sensitivity.

Pipeline for one dimension: raw value per opportunity (measured, derived or estimated)
-> 0-100 score by the dimension's :class:`NormalizationRule` -> multiplied by its weight.
The priority score is the weighted mean of the dimension scores (0-100). Rankings are
always computed from scores (descending, ties broken by opportunity id), never assigned.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from transmutiq.prioritization.config import (
    DIMENSIONS,
    Dimension,
    EvidenceType,
    NormalizationRule,
    PrioritizationConfig,
    ScoringWeights,
)

SCORE_DECIMALS = 4

#: Evidence credit used for the evidence-quality indicator.
EVIDENCE_CREDIT: dict[EvidenceType, float] = {
    EvidenceType.MEASURED: 1.0,
    EvidenceType.DERIVED: 0.5,     # measured volume x assumed minutes
    EvidenceType.ESTIMATED: 0.0,
    EvidenceType.MISSING: 0.0,
}


@dataclass(frozen=True)
class RawValue:
    """A dimension input for one opportunity, with its provenance."""

    value: float | None
    evidence: EvidenceType
    unit: str = ""
    source: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if self.value is None and self.evidence is not EvidenceType.MISSING:
            object.__setattr__(self, "evidence", EvidenceType.MISSING)
        if self.value is not None and (math.isnan(self.value) or math.isinf(self.value)):
            raise ValueError("raw values must be finite numbers or None")


@dataclass(frozen=True)
class DimensionScore:
    dimension: Dimension
    raw: RawValue
    normalized: float | None          # 0-100, None when missing (before the missing policy)
    applied: float | None             # score used in the weighted sum (after the missing policy)
    weight_pct: float
    effective_weight_pct: float       # weight after renormalisation (0 for excluded missing dimensions)
    contribution: float               # effective_weight_pct / 100 x applied
    imputed: bool = False


@dataclass(frozen=True)
class OpportunityScore:
    opportunity_id: str
    priority_score: float
    dimensions: tuple[DimensionScore, ...]
    score_coverage: float             # share of the total weight backed by evidence (not missing)
    evidence_quality: float           # weighted evidence credit (measured 1, derived 0.5, estimated/missing 0)
    confidence: str                   # high / medium / low
    missing_dimensions: tuple[str, ...] = field(default_factory=tuple)


def _clip(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def normalize(values: Mapping[str, float | None], rule: NormalizationRule) -> dict[str, float | None]:
    """Map raw values to 0-100 according to ``rule``; None stays None (handled by the missing policy)."""
    present = {k: float(v) for k, v in values.items() if v is not None}
    out: dict[str, float | None] = {k: None for k in values}
    if not present:
        return out
    tied = False
    if rule.method == "fixed":
        assert rule.lower is not None and rule.upper is not None
        for k, v in present.items():
            out[k] = _clip((v - rule.lower) / (rule.upper - rule.lower) * 100.0)
    else:
        if rule.method == "minmax_log":
            if any(v < 0 for v in present.values()):
                raise ValueError("minmax_log needs non-negative values")
            present = {k: math.log10(1.0 + v) for k, v in present.items()}
        lo, hi = min(present.values()), max(present.values())
        tied = math.isclose(hi, lo, rel_tol=0, abs_tol=1e-12)
        for k, v in present.items():
            out[k] = rule.tie_score if tied else (v - lo) / (hi - lo) * 100.0
    if rule.direction == "lower_is_better" and not tied:
        out = {k: (None if v is None else 100.0 - v) for k, v in out.items()}
    return {k: (None if v is None else round(v, 6)) for k, v in out.items()}


def confidence_label(evidence_quality: float, thresholds: tuple[float, float]) -> str:
    high, medium = thresholds
    if evidence_quality >= high - 1e-9:
        return "high"
    if evidence_quality >= medium - 1e-9:
        return "medium"
    return "low"


def score_opportunities(raw: Mapping[str, Mapping[Dimension, RawValue]], config: PrioritizationConfig,
                        weights: ScoringWeights | None = None) -> list[OpportunityScore]:
    """Score every opportunity in ``raw`` (dict opportunity_id -> dimension -> RawValue)."""
    weights = weights or config.weights
    ids = list(raw)
    normalized: dict[Dimension, dict[str, float | None]] = {}
    for dim in DIMENSIONS:
        normalized[dim] = normalize({i: raw[i][dim].value for i in ids}, config.normalization[dim])

    results: list[OpportunityScore] = []
    for opp_id in ids:
        available_weight = sum(weights.weights[d] for d in DIMENSIONS if normalized[d][opp_id] is not None)
        total_weight = sum(weights.weights.values())  # 100
        dims: list[DimensionScore] = []
        missing: list[str] = []
        for dim in DIMENSIONS:
            w = weights.weights[dim]
            n = normalized[dim][opp_id]
            imputed = False
            if n is None:
                missing.append(dim.value)
                if config.missing_policy == "renormalize":
                    applied, eff = None, 0.0
                else:
                    applied = config.neutral_score if config.missing_policy == "neutral" else 0.0
                    eff, imputed = w, True
            else:
                applied = n
                if config.missing_policy == "renormalize":
                    eff = (w / available_weight * total_weight) if available_weight > 0 else 0.0
                else:
                    eff = w
            contribution = 0.0 if applied is None else eff / 100.0 * applied
            dims.append(DimensionScore(dimension=dim, raw=raw[opp_id][dim], normalized=n, applied=applied,
                                       weight_pct=w, effective_weight_pct=round(eff, 6),
                                       contribution=round(contribution, 6), imputed=imputed))
        score = round(sum(d.contribution for d in dims), SCORE_DECIMALS)
        coverage = available_weight / total_weight if total_weight else 0.0
        quality = sum(weights.weights[d.dimension] * EVIDENCE_CREDIT[d.raw.evidence] for d in dims) / total_weight
        results.append(OpportunityScore(
            opportunity_id=opp_id, priority_score=score, dimensions=tuple(dims), score_coverage=round(coverage, 4),
            evidence_quality=round(quality, 4), confidence=confidence_label(quality, config.confidence_thresholds),
            missing_dimensions=tuple(missing)))
    return results


def rank(scores: Sequence[OpportunityScore] | Mapping[str, float]) -> dict[str, int]:
    """Standard competition ranking (1 = best, ties share a rank: 1, 2, 2, 4), like SQL ``rank()``.

    Scores are compared at 4 decimals; the opportunity id only orders tied rows for display.
    """
    pairs = (list(scores.items()) if isinstance(scores, Mapping)
             else [(s.opportunity_id, s.priority_score) for s in scores])
    pairs.sort(key=lambda p: (-round(p[1], SCORE_DECIMALS), p[0]))
    ranks: dict[str, int] = {}
    previous: float | None = None
    current = 0
    for position, (opp_id, value) in enumerate(pairs, start=1):
        value = round(value, SCORE_DECIMALS)
        if previous is None or value != previous:
            current = position
            previous = value
        ranks[opp_id] = current
    return ranks


def perturb_weights(weights: ScoringWeights, dim: Dimension, delta_pct: float) -> ScoringWeights | None:
    """Shift one weight by ``delta_pct`` points and rescale the others proportionally to keep the sum at 100.

    Returns None when the shift is impossible (weight would leave [0, 100] or no other weight to rescale).
    """
    current = weights.weights[dim]
    target = current + delta_pct
    if target < 0 or target > 100:
        return None
    others = {d: w for d, w in weights.weights.items() if d is not dim}
    other_total = sum(others.values())
    if other_total <= 0:
        return None
    factor = (100.0 - target) / other_total
    new = {d: w * factor for d, w in others.items()}
    new[dim] = target
    # absorb floating-point residue in the perturbed dimension
    residue = 100.0 - sum(new.values())
    new[dim] += residue
    return ScoringWeights(weights=new)


@dataclass(frozen=True)
class WeightScenario:
    scenario_id: str
    description: str
    dimension: str | None
    delta_pct: float
    weights: ScoringWeights


def weight_scenarios(config: PrioritizationConfig) -> list[WeightScenario]:
    step = config.weight_sensitivity_step
    out = [WeightScenario("baseline", "Configured weights", None, 0.0, config.weights),
           WeightScenario("equal_weights", "All nine dimensions weighted equally (11.11 % each)", None, 0.0,
                          ScoringWeights(weights={d: 100.0 / len(DIMENSIONS) for d in DIMENSIONS}))]
    for dim in DIMENSIONS:
        for sign in (+1, -1):
            w = perturb_weights(config.weights, dim, sign * step)
            if w is None:
                continue
            label = f"{dim.value}_{'plus' if sign > 0 else 'minus'}_{step:g}pp"
            out.append(WeightScenario(label, f"{dim.value} weight {'+' if sign > 0 else '-'}{step:g} points, "
                                             "others rescaled proportionally", dim.value, sign * step, w))
    return out


def weight_sensitivity(raw: Mapping[str, Mapping[Dimension, RawValue]],
                       config: PrioritizationConfig) -> list[dict[str, object]]:
    """Scores and ranks of every opportunity under each weight scenario, with the rank change vs baseline."""
    rows: list[dict[str, object]] = []
    baseline = score_opportunities(raw, config)
    base_rank = rank(baseline)
    base_score = {s.opportunity_id: s.priority_score for s in baseline}
    for ws in weight_scenarios(config):
        scored = score_opportunities(raw, config, ws.weights)
        ranks = rank(scored)
        for s in scored:
            rows.append({
                "weight_scenario": ws.scenario_id, "description": ws.description, "dimension": ws.dimension,
                "weight_delta_pct": ws.delta_pct, "opportunity_id": s.opportunity_id,
                "priority_score": s.priority_score, "priority_rank": ranks[s.opportunity_id],
                "baseline_score": base_score[s.opportunity_id], "baseline_rank": base_rank[s.opportunity_id],
                "rank_change": base_rank[s.opportunity_id] - ranks[s.opportunity_id],
            })
    return rows
