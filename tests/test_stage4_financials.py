"""Stage 4 business case: formulas, edge cases, benefit layers, scenarios and double-counting protection."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.stage4_support import TOY_METRICS, toy_config
from transmutiq.prioritization.catalogue import default_config
from transmutiq.prioritization.config import Opportunity, PoolClaim, Scenario
from transmutiq.prioritization.financials import (
    DoubleCountingError,
    break_even,
    compute_financials,
    financial_sensitivity,
    payback_months,
    pool_allocation,
    resolve_claims,
    roi_percent,
    run_scenarios,
)


def _base(cfg, metrics=TOY_METRICS):  # type: ignore[no-untyped-def]
    return compute_financials(cfg.opportunities[0], cfg, metrics, cfg.scenario("base"))


# --- pure formulas -----------------------------------------------------------------------------------
def test_roi_formula_matches_the_specification() -> None:
    # ((gross - recurring - implementation) / implementation) x 100
    assert roi_percent(720.0, 120.0, 1200.0) == (-50.0, "negative")
    assert roi_percent(5000.0, 1000.0, 2000.0) == (100.0, "positive")
    assert roi_percent(1120.0, 120.0, 1000.0) == (0.0, "break_even")


def test_roi_edge_cases() -> None:
    assert roi_percent(100.0, 10.0, 0.0) == (None, "not_defined_zero_investment")
    assert roi_percent(100.0, None, 10.0) == (None, "missing_cost_assumption")
    assert roi_percent(100.0, 10.0, None) == (None, "missing_cost_assumption")
    assert roi_percent(None, 10.0, 10.0) == (None, "missing_labour_estimate")


def test_payback_formula_and_statuses() -> None:
    assert payback_months(1200.0, 600.0, 36) == (24.0, "within_horizon")
    assert payback_months(3000.0, 600.0, 36) == (60.0, "beyond_horizon")
    assert payback_months(0.0, 600.0, 36) == (0.0, "immediate")
    assert payback_months(1200.0, 0.0, 36) == (None, "no_payback")
    assert payback_months(1200.0, -50.0, 36) == (None, "no_payback")
    assert payback_months(0.0, -50.0, 36) == (None, "no_payback")
    assert payback_months(None, 600.0, 36) == (None, "missing_cost_assumption")
    assert payback_months(1200.0, None, 36) == (None, "missing_labour_estimate")


def test_break_even() -> None:
    max_cost, k = break_even(720.0, 120.0, 1200.0, 36)
    assert max_cost == 1800.0 and k == pytest.approx((1200 * 12 / 36 + 120) / 720, abs=1e-4)
    assert break_even(100.0, 500.0, 1000.0, 36)[0] == 0.0          # negative net: nothing is recovered
    assert break_even(0.0, 100.0, 1000.0, 36)[1] is None           # zero benefit: no volume pays back
    assert break_even(None, 100.0, 1000.0, 36) == (None, None)


# --- full calculation ------------------------------------------------------------------------------------
def test_hand_calculated_business_case() -> None:
    r = _base(toy_config())
    # pool: 60 units x 6 min / 60 = 6 h/month; automation 50 %
    assert r.current_manual_hours_per_month == 6.0
    assert r.automated_hours_per_month == 3.0 and r.monthly_hours_saved == 3.0
    assert r.annual_hours_saved == 36.0                              # monthly x 12
    assert r.potential_cost_avoidance == 1440.0                      # 36 h x EUR 40
    assert r.annual_gross_benefit == 720.0                           # x realizable factor 0.5
    assert r.net_annual_benefit == 600.0                             # - recurring 120
    assert r.roi_pct == -50.0 and r.payback_months == 24.0 and r.payback_status == "within_horizon"
    assert r.first_year_net_benefit == -600.0 and r.horizon_net_benefit == 600.0
    assert r.capacity_released_fte == pytest.approx(36 / 1600, abs=1e-4)
    assert r.monthly_transaction_volume == 100.0 and r.calculation_status == "complete"


def test_benefit_layers_are_separate_and_ordered() -> None:
    r = _base(toy_config())
    assert r.annual_hours_saved > 0
    assert r.potential_cost_avoidance >= r.annual_gross_benefit >= r.net_annual_benefit


def test_zero_implementation_cost() -> None:
    r = _base(toy_config(impl=0.0))
    assert r.roi_pct is None and r.roi_status == "not_defined_zero_investment"
    assert r.payback_months == 0.0 and r.payback_status == "immediate"


def test_negative_net_benefit_has_no_payback() -> None:
    r = _base(toy_config(recurring=5000.0))
    assert r.net_annual_benefit == 720.0 - 5000.0
    assert r.payback_months is None and r.payback_status == "no_payback"
    assert r.roi_pct == pytest.approx((720 - 5000 - 1200) / 1200 * 100, abs=0.01)
    assert r.max_implementation_cost_within_horizon == 0.0


def test_zero_transaction_volume() -> None:
    metrics = TOY_METRICS | {"units": 0.0, "vol": 0.0}
    r = _base(toy_config(), metrics)
    assert r.current_manual_hours_per_month == 0.0 and r.annual_gross_benefit == 0.0
    assert r.net_annual_benefit == -120.0 and r.payback_status == "no_payback"
    assert r.break_even_volume_multiplier is None


def test_missing_labour_estimate() -> None:
    r = _base(toy_config(minutes=None))
    assert r.current_manual_hours_per_month is None and r.annual_gross_benefit is None
    assert r.roi_pct is None and r.payback_months is None
    assert r.calculation_status == "missing_labour_estimate" and "minutes_per_unit" in r.notes


def test_missing_automation_share() -> None:
    r = _base(toy_config(share=None))
    assert r.monthly_hours_saved is None and r.calculation_status == "missing_labour_estimate"


@pytest.mark.parametrize("field", ["impl", "recurring"])
def test_missing_cost_assumption(field: str) -> None:
    r = _base(toy_config(**{field: None}))
    assert r.annual_hours_saved == 36.0                              # hours are still known
    assert r.roi_pct is None and r.roi_status == "missing_cost_assumption"
    assert r.calculation_status == "partial"


def test_missing_volume_metric_is_reported() -> None:
    r = _base(toy_config(), {k: v for k, v in TOY_METRICS.items() if k != "vol"})
    assert r.monthly_transaction_volume is None and "volume not measured" in r.notes


def test_uncertain_feasibility_haircut() -> None:
    scen = (Scenario(name="base", description="b", confidence_adjustment={"high": 1, "medium": 1, "low": 0.5}),)
    low = _base(toy_config(confidence="low", scenarios=scen))
    high = _base(toy_config(confidence="high", scenarios=scen))
    assert low.automation_share_effective == 0.25 and high.automation_share_effective == 0.5
    assert low.monthly_hours_saved == pytest.approx(high.monthly_hours_saved / 2)


def test_scenarios_apply_multipliers_without_changing_measured_volume() -> None:
    scen = (Scenario(name="conservative", description="c", minutes_multiplier=0.5, automation_share_multiplier=0.5,
                     realizable_savings_factor=0.25, implementation_cost_multiplier=2.0, recurring_cost_multiplier=2.0),
            Scenario(name="base", description="b"),
            Scenario(name="optimistic", description="o", automation_share_multiplier=10.0, max_automation_share=0.9))
    cfg = toy_config(scenarios=scen)
    res = {r.scenario: r for r in run_scenarios(cfg, TOY_METRICS)}
    c, b, o = res["conservative"], res["base"], res["optimistic"]
    assert c.monthly_transaction_volume == b.monthly_transaction_volume == o.monthly_transaction_volume
    assert c.current_manual_hours_per_month == 3.0                    # minutes halved
    assert c.monthly_hours_saved == 0.75                              # 3 h x 25 %
    assert c.annual_gross_benefit == pytest.approx(0.75 * 12 * 40 * 0.25)
    assert c.implementation_cost == 2400.0 and c.annual_recurring_cost == 240.0
    assert o.automation_share_effective == 0.9                        # capped
    assert c.net_annual_benefit < b.net_annual_benefit < o.net_annual_benefit


# --- double counting -------------------------------------------------------------------------------------
def test_assumed_pool_shares_above_100_percent_are_rejected() -> None:
    second = Opportunity(opportunity_id="OPP-02", name="Other", description="d", automation_approach="a",
                         implemented_in_stage="t", volume_metric="vol",
                         pool_claims=(PoolClaim(pool_id="P_A", share=0.3),), automation_share=0.5)
    with pytest.raises(ValidationError, match="double counting"):
        toy_config(extra_opportunities=(second,))


def test_measured_pool_shares_above_100_percent_are_rejected_at_run_time() -> None:
    second = Opportunity(opportunity_id="OPP-02", name="Other", description="d", automation_approach="a",
                         implemented_in_stage="t", volume_metric="vol",
                         pool_claims=(PoolClaim(pool_id="P_B", share_metric="mix_b"),), automation_share=0.5)
    cfg = toy_config(extra_opportunities=(second,), extra_claims=(PoolClaim(pool_id="P_B", share=0.8),))
    resolve_claims(cfg, TOY_METRICS | {"mix_b": 0.2})               # exactly 100 %: allowed
    with pytest.raises(DoubleCountingError):
        resolve_claims(cfg, TOY_METRICS | {"mix_b": 0.3})
    with pytest.raises(DoubleCountingError):
        resolve_claims(cfg, TOY_METRICS | {"mix_b": 1.5})


def test_shared_pool_savings_add_up_to_at_most_the_pool() -> None:
    second = Opportunity(opportunity_id="OPP-02", name="Other", description="d", automation_approach="a",
                         implemented_in_stage="t", volume_metric="vol",
                         pool_claims=(PoolClaim(pool_id="P_B", share=0.6),), automation_share=1.0,
                         implementation_cost_eur=1, recurring_cost_eur_per_year=0)
    cfg = toy_config(extra_opportunities=(second,), extra_claims=(PoolClaim(pool_id="P_B", share=0.4),),
                     share=1.0)
    res = run_scenarios(cfg, TOY_METRICS)
    pool_b_hours = 60 * 10 / 60
    pool_a_hours = 60 * 6 / 60
    total_saved = sum(r.monthly_hours_saved for r in res)
    assert total_saved <= pool_a_hours + pool_b_hours                  # never more than the pools hold
    assert total_saved == pytest.approx(0.95 * (pool_a_hours + pool_b_hours))  # 100 % capped at 95 %
    alloc = {p["pool_id"]: p for p in pool_allocation(cfg, TOY_METRICS)}
    assert alloc["P_B"]["claimed_share"] == 1.0 and alloc["P_B"]["unclaimed_share"] == 0.0


def test_default_catalogue_claims_every_pool_at_most_once() -> None:
    cfg = default_config()
    metrics = {p.volume_metric: 10.0 for p in cfg.pools} | {
        f"exception_mix_{g}": 1 / 9 for g in ("capture", "duplicate", "po_matching", "gr_matching", "vat",
                                              "supplier_data", "approval", "payment", "other")}
    assert all(p["claimed_share"] <= 1.0 for p in pool_allocation(cfg, metrics))


def test_financial_sensitivity_moves_in_the_expected_direction() -> None:
    rows = financial_sensitivity(toy_config(), TOY_METRICS)
    by = {(r["driver"], r["direction"]): r for r in rows}
    assert by[("hourly_labour_cost", "high")]["net_annual_benefit_change"] > 0
    assert by[("recurring_cost", "high")]["net_annual_benefit_change"] < 0
    assert by[("implementation_cost", "high")]["roi_pct_change"] < 0
    assert by[("implementation_cost", "high")]["net_annual_benefit_change"] == 0
    assert len(rows) == 6 * 2
