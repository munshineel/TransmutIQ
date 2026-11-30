"""Stage 4 scoring: weight validation, normalisation, weighted scores, missing metrics, ranking, sensitivity."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from tests.stage4_support import ALL_DIMS
from transmutiq.prioritization.catalogue import DEFAULT_WEIGHTS, default_config
from transmutiq.prioritization.config import Dimension, EvidenceType, NormalizationRule, ScoringWeights
from transmutiq.prioritization.scoring import (
    RawValue,
    normalize,
    perturb_weights,
    rank,
    score_opportunities,
    weight_scenarios,
    weight_sensitivity,
)

D = Dimension


# --- weights -------------------------------------------------------------------------------------
def test_default_weights_sum_to_100_and_are_non_negative() -> None:
    w = default_config().weights.weights
    assert math.isclose(sum(w.values()), 100.0) and min(w.values()) >= 0 and set(w) == set(ALL_DIMS)


@pytest.mark.parametrize("change, message", [
    ({D.ERROR_RATE: -5.0, D.REWORK_RATE: 25.0}, "negative"),
    ({D.ERROR_RATE: 11.0}, "sum to 100"),
    ({D.ERROR_RATE: float("nan")}, "finite"),
])
def test_invalid_weights_are_rejected(change: dict[Dimension, float], message: str) -> None:
    weights = dict(DEFAULT_WEIGHTS) | change
    with pytest.raises(ValidationError, match=message):
        ScoringWeights(weights=weights)


def test_missing_weight_is_rejected() -> None:
    weights = dict(DEFAULT_WEIGHTS)
    weights.pop(D.STANDARDIZATION)
    with pytest.raises(ValidationError, match="missing"):
        ScoringWeights(weights=weights)


def test_weights_are_configured_independently() -> None:
    w = ScoringWeights(weights={d: (100.0 if d is D.TRANSACTION_VOLUME else 0.0) for d in ALL_DIMS})
    assert w.fraction(D.TRANSACTION_VOLUME) == 1.0 and w.fraction(D.ERROR_RATE) == 0.0


@pytest.mark.parametrize("delta", [5.0, -5.0, 20.0])
def test_perturbed_weights_still_sum_to_100(delta: float) -> None:
    w = perturb_weights(default_config().weights, D.MANUAL_PROCESSING_TIME, delta)
    assert w is not None
    assert math.isclose(sum(w.weights.values()), 100.0, abs_tol=1e-9)
    assert math.isclose(w.weights[D.MANUAL_PROCESSING_TIME], 20.0 + delta)


def test_impossible_perturbation_returns_none() -> None:
    assert perturb_weights(default_config().weights, D.IMPLEMENTATION_COST, -10.0) is None


# --- normalisation ---------------------------------------------------------------------------------
def test_minmax_normalisation() -> None:
    out = normalize({"a": 10, "b": 20, "c": 15}, NormalizationRule(method="minmax"))
    assert out == {"a": 0.0, "b": 100.0, "c": 50.0}


def test_minmax_lower_is_better_inverts() -> None:
    out = normalize({"a": 10, "b": 20}, NormalizationRule(method="minmax", direction="lower_is_better"))
    assert out == {"a": 100.0, "b": 0.0}


def test_minmax_log_dampens_magnitudes() -> None:
    out = normalize({"a": 0, "b": 9, "c": 99}, NormalizationRule(method="minmax_log"))
    assert out["a"] == 0.0 and out["c"] == 100.0 and math.isclose(out["b"], 50.0)


def test_fixed_normalisation_clips_to_bounds() -> None:
    rule = NormalizationRule(method="fixed", lower=1, upper=5)
    assert normalize({"a": 1, "b": 3, "c": 5, "d": 7}, rule) == {"a": 0.0, "b": 50.0, "c": 100.0, "d": 100.0}
    inverted = normalize({"a": 1, "b": 4}, NormalizationRule(method="fixed", lower=1, upper=5,
                                                             direction="lower_is_better"))
    assert inverted == {"a": 100.0, "b": 25.0}


def test_ties_get_the_tie_score_in_both_directions() -> None:
    for direction in ("higher_is_better", "lower_is_better"):
        out = normalize({"a": 3, "b": 3}, NormalizationRule(method="minmax", direction=direction))
        assert out == {"a": 50.0, "b": 50.0}


def test_missing_values_stay_missing_and_do_not_shift_the_scale() -> None:
    out = normalize({"a": 10, "b": None, "c": 20}, NormalizationRule(method="minmax"))
    assert out == {"a": 0.0, "b": None, "c": 100.0}


def test_fixed_rule_requires_bounds() -> None:
    with pytest.raises(ValidationError):
        NormalizationRule(method="fixed", lower=5, upper=1)


# --- weighted score ----------------------------------------------------------------------------------
def _raw(values: dict[str, dict[Dimension, float | None]]) -> dict[str, dict[Dimension, RawValue]]:
    return {k: {d: RawValue(v.get(d, 1.0), EvidenceType.MEASURED) for d in ALL_DIMS} | {
        d: RawValue(v[d], EvidenceType.MEASURED if v[d] is not None else EvidenceType.MISSING)
        for d in v} for k, v in values.items()}


def _simple_config(**kw):  # type: ignore[no-untyped-def]
    cfg = default_config()
    rules = {d: NormalizationRule(method="fixed", lower=0, upper=1) for d in ALL_DIMS}
    return cfg.model_copy(update={"normalization": rules, **kw})


def test_priority_score_is_the_weighted_mean_of_dimension_scores() -> None:
    cfg = _simple_config()
    raw = _raw({"OPP-01": {d: 0.5 for d in ALL_DIMS}, "OPP-02": {d: 1.0 for d in ALL_DIMS}})
    scores = {s.opportunity_id: s for s in score_opportunities(raw, cfg)}
    assert scores["OPP-01"].priority_score == 50.0 and scores["OPP-02"].priority_score == 100.0
    raw2 = _raw({"OPP-01": {d: (1.0 if d is D.MANUAL_PROCESSING_TIME else 0.0) for d in ALL_DIMS}})
    (s,) = score_opportunities(raw2, cfg)
    assert s.priority_score == pytest.approx(DEFAULT_WEIGHTS[D.MANUAL_PROCESSING_TIME])  # 100 x 20 %
    assert sum(d.contribution for d in s.dimensions) == pytest.approx(s.priority_score)


def test_missing_policy_renormalize_rescales_remaining_weights() -> None:
    cfg = _simple_config(missing_policy="renormalize")
    raw = _raw({"OPP-01": {d: 0.8 for d in ALL_DIMS} | {D.ERROR_RATE: None}})
    (s,) = score_opportunities(raw, cfg)
    assert s.priority_score == pytest.approx(80.0)
    assert s.missing_dimensions == ("error_rate",)
    assert s.score_coverage == pytest.approx(0.9)
    err = next(d for d in s.dimensions if d.dimension is D.ERROR_RATE)
    assert err.applied is None and err.effective_weight_pct == 0.0
    assert sum(d.effective_weight_pct for d in s.dimensions) == pytest.approx(100.0)


@pytest.mark.parametrize("policy, expected", [("neutral", 0.9 * 80 + 0.1 * 50), ("zero", 0.9 * 80)])
def test_missing_policy_neutral_and_zero(policy: str, expected: float) -> None:
    cfg = _simple_config(missing_policy=policy)
    raw = _raw({"OPP-01": {d: 0.8 for d in ALL_DIMS} | {D.ERROR_RATE: None}})
    (s,) = score_opportunities(raw, cfg)
    assert s.priority_score == pytest.approx(expected)
    assert next(d for d in s.dimensions if d.dimension is D.ERROR_RATE).imputed


def test_evidence_quality_and_confidence() -> None:
    cfg = default_config()
    measured = {d: RawValue(1.0, EvidenceType.MEASURED) for d in ALL_DIMS}
    estimated = {d: RawValue(1.0, EvidenceType.ESTIMATED) for d in ALL_DIMS}
    scores = {s.opportunity_id: s for s in score_opportunities({"A": measured, "B": estimated}, cfg)}
    assert scores["A"].evidence_quality == 1.0 and scores["A"].confidence == "high"
    assert scores["B"].evidence_quality == 0.0 and scores["B"].confidence == "low"


def test_raw_value_without_value_is_missing() -> None:
    assert RawValue(None, EvidenceType.MEASURED).evidence is EvidenceType.MISSING
    with pytest.raises(ValueError):
        RawValue(float("inf"), EvidenceType.MEASURED)


# --- ranking ----------------------------------------------------------------------------------------
def test_rank_orders_by_score_and_shares_ties() -> None:
    assert rank({"OPP-01": 50.0, "OPP-02": 70.0, "OPP-03": 50.0, "OPP-04": 10.0}) == {
        "OPP-02": 1, "OPP-01": 2, "OPP-03": 2, "OPP-04": 4}


def test_rank_is_derived_from_scores_not_input_order() -> None:
    a = rank({"OPP-01": 1.0, "OPP-02": 3.0, "OPP-03": 2.0})
    b = rank({"OPP-03": 2.0, "OPP-01": 1.0, "OPP-02": 3.0})
    assert a == b == {"OPP-02": 1, "OPP-03": 2, "OPP-01": 3}


def test_weight_sensitivity_covers_every_dimension_and_baseline() -> None:
    cfg = default_config()
    scenarios = weight_scenarios(cfg)
    ids = [s.scenario_id for s in scenarios]
    assert ids[:2] == ["baseline", "equal_weights"]
    assert {s.dimension for s in scenarios if s.dimension} == {d.value for d in ALL_DIMS}
    raw = _raw({"OPP-01": {d: 0.2 for d in ALL_DIMS}, "OPP-02": {d: 0.9 for d in ALL_DIMS}})
    rows = weight_sensitivity(raw, cfg)
    base = [r for r in rows if r["weight_scenario"] == "baseline"]
    assert all(r["rank_change"] == 0 for r in base)
    assert all(r["priority_rank"] == (1 if r["opportunity_id"] == "OPP-02" else 2) for r in rows)
