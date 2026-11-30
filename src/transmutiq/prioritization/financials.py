"""Financial business case: effort pools, hours saved, benefit layers, ROI, payback, scenarios.

Formulas (per opportunity and scenario; ``m`` = months per year = 12):

* pool baseline hours / month   = measured pool volume per month x assumed minutes per unit x minutes multiplier / 60
* current manual hours / month  = sum over claimed pools of (claimed share x pool baseline hours)
* effective automation share    = min(automation share x scenario multiplier x confidence adjustment, max share)
* automated (residual) hours    = current manual hours x (1 - effective automation share)
* monthly hours saved           = current manual hours - automated hours
* annual hours saved            = monthly hours saved x 12                              (1. capacity released)
* potential cost avoidance      = annual hours saved x hourly labour cost              (2. if all capacity were redeployed)
* annual gross benefit          = annual hours saved x hourly labour cost x realizable savings factor
                                                                                        (3. realizable financial savings)
* net annual benefit            = annual gross benefit - annual recurring cost         (4. net financial benefit)
* ROI %                         = (annual gross benefit - annual recurring cost - initial implementation cost)
                                  / initial implementation cost x 100   (first-year ROI, net of the investment)
* payback months                = initial implementation cost / (net annual benefit / 12)

Edge cases (status columns make every one explicit):

* implementation cost = 0       -> ROI undefined (``not_defined_zero_investment``); payback 0 if net > 0 (``immediate``)
* net annual benefit <= 0       -> payback None (``no_payback``): recurring costs absorb the benefit, the
                                   investment is never recovered; ROI is still computed (negative)
* zero transaction volume       -> 0 hours, 0 benefit, net = -recurring cost -> ``no_payback``
* missing labour estimate       -> hours and all money columns None (``missing_labour_estimate``)
* missing cost assumption       -> ROI / payback None (``missing_cost_assumption``); hours still computed
* uncertain feasibility         -> scenario confidence adjustment of the automation share (documented haircut)

Double counting: every opportunity claims a share of measured effort pools and the claimed
shares of a pool may not exceed 100 % (:class:`DoubleCountingError`). Portfolio totals are
therefore plain sums with no effort counted twice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

from transmutiq.prioritization.config import (
    WEIGHT_TOLERANCE,
    FinancialAssumptions,
    Opportunity,
    PrioritizationConfig,
    Scenario,
)

MONEY_DECIMALS = 2
HOUR_DECIMALS = 4


class DoubleCountingError(ValueError):
    """Claimed shares of an effort pool exceed 100 %."""


@dataclass(frozen=True)
class PoolBaseline:
    pool_id: str
    name: str
    volume_metric: str
    volume_per_month: float | None
    minutes_per_unit: float | None
    baseline_hours_per_month: float | None
    missing_reason: str | None = None


@dataclass(frozen=True)
class ResolvedClaim:
    opportunity_id: str
    pool_id: str
    share: float | None
    share_source: str            # 'assumption' | 'measured'
    share_metric: str | None
    basis: str


def _metric(metrics: Mapping[str, float | None], key: str | None) -> float | None:
    if key is None:
        return None
    value = metrics.get(key)
    return None if value is None else float(value)


def pool_baselines(config: PrioritizationConfig, metrics: Mapping[str, float | None],
                   minutes_multiplier: float = 1.0) -> dict[str, PoolBaseline]:
    out: dict[str, PoolBaseline] = {}
    for p in config.pools:
        volume = _metric(metrics, p.volume_metric)
        reason = None
        if volume is None:
            reason = f"volume metric {p.volume_metric!r} not available"
        elif p.minutes_per_unit is None:
            reason = "missing labour estimate (minutes_per_unit)"
        hours = None if reason else volume * p.minutes_per_unit * minutes_multiplier / 60.0  # type: ignore[operator]
        out[p.pool_id] = PoolBaseline(p.pool_id, p.name, p.volume_metric, volume,
                                      None if p.minutes_per_unit is None else p.minutes_per_unit * minutes_multiplier,
                                      None if hours is None else round(hours, 6), reason)
    return out


def resolve_claims(config: PrioritizationConfig, metrics: Mapping[str, float | None]) -> list[ResolvedClaim]:
    """Resolve assumed and measured pool shares and enforce the 100 % cap per pool."""
    claims: list[ResolvedClaim] = []
    totals: dict[str, float] = {}
    for opp in config.enabled_opportunities:
        for c in opp.pool_claims:
            if c.share is not None:
                share, source = c.share, "assumption"
            else:
                share, source = _metric(metrics, c.share_metric), "measured"
                if share is not None and not -WEIGHT_TOLERANCE <= share <= 1 + WEIGHT_TOLERANCE:
                    raise DoubleCountingError(f"measured share {c.share_metric}={share} is outside [0, 1]")
            claims.append(ResolvedClaim(opp.opportunity_id, c.pool_id, share, source, c.share_metric, c.basis))
            if share is not None:
                totals[c.pool_id] = totals.get(c.pool_id, 0.0) + share
    over = {p: round(t, 6) for p, t in totals.items() if t > 1 + WEIGHT_TOLERANCE}
    if over:
        raise DoubleCountingError(f"claimed shares exceed 100 % for pools {over}; the same effort would be "
                                  "counted as savings by more than one opportunity")
    return claims


def pool_allocation(config: PrioritizationConfig, metrics: Mapping[str, float | None]) -> list[dict[str, object]]:
    """One row per pool: baseline hours and how much of it the enabled opportunities claim."""
    baselines = pool_baselines(config, metrics)
    claims = resolve_claims(config, metrics)
    rows = []
    for pool in config.pools:
        b = baselines[pool.pool_id]
        mine = [c for c in claims if c.pool_id == pool.pool_id]
        claimed = sum(c.share for c in mine if c.share is not None)
        rows.append({
            "pool_id": pool.pool_id, "pool_name": pool.name, "description": pool.description,
            "volume_metric": pool.volume_metric, "volume_per_month": b.volume_per_month,
            "minutes_per_unit": pool.minutes_per_unit, "minutes_basis": pool.minutes_basis,
            "baseline_hours_per_month": b.baseline_hours_per_month,
            "claimed_share": round(claimed, 6), "unclaimed_share": round(max(0.0, 1.0 - claimed), 6),
            "claimed_hours_per_month": None if b.baseline_hours_per_month is None
            else round(b.baseline_hours_per_month * claimed, 6),
            "claiming_opportunities": ", ".join(f"{c.opportunity_id} ({c.share:.4f})" if c.share is not None
                                                else f"{c.opportunity_id} (missing)" for c in mine),
            "missing_reason": b.missing_reason,
        })
    return rows


# ---------------------------------------------------------------------------------------------------
# core formulas (pure functions, unit-tested)
# ---------------------------------------------------------------------------------------------------
def roi_percent(gross: float | None, recurring: float | None, implementation: float | None
                ) -> tuple[float | None, str]:
    if gross is None:
        return None, "missing_labour_estimate"
    if implementation is None or recurring is None:
        return None, "missing_cost_assumption"
    if implementation == 0:
        return None, "not_defined_zero_investment"
    value = (gross - recurring - implementation) / implementation * 100.0
    return round(value, 2), "positive" if value > 0 else ("break_even" if value == 0 else "negative")


def payback_months(implementation: float | None, net_annual: float | None, horizon_months: float,
                   months_per_year: int = 12) -> tuple[float | None, str]:
    if net_annual is None:
        return None, "missing_labour_estimate"
    if implementation is None:
        return None, "missing_cost_assumption"
    if net_annual <= 0:
        return None, "no_payback"
    if implementation == 0:
        return 0.0, "immediate"
    months = implementation / (net_annual / months_per_year)
    return round(months, 2), "within_horizon" if months <= horizon_months + 1e-9 else "beyond_horizon"


def break_even(gross: float | None, recurring: float | None, implementation: float | None,
               horizon_months: float, months_per_year: int = 12) -> tuple[float | None, float | None]:
    """(maximum implementation cost recovered within the horizon, volume multiplier needed to pay back in it).

    The volume multiplier assumes benefits scale linearly with volume and costs do not.
    """
    if gross is None or recurring is None:
        return None, None
    net = gross - recurring
    max_cost = max(0.0, net * horizon_months / months_per_year)
    if implementation is None or gross <= 0:
        return round(max_cost, 2), None
    needed = implementation * months_per_year / horizon_months + recurring
    return round(max_cost, 2), round(needed / gross, 4)


@dataclass(frozen=True)
class FinancialResult:
    opportunity_id: str
    scenario: str
    currency: str
    monthly_transaction_volume: float | None
    current_manual_hours_per_month: float | None
    automated_hours_per_month: float | None
    monthly_hours_saved: float | None
    annual_hours_saved: float | None
    capacity_released_fte: float | None
    potential_cost_avoidance: float | None
    annual_gross_benefit: float | None
    annual_recurring_cost: float | None
    net_annual_benefit: float | None
    implementation_cost: float | None
    first_year_net_benefit: float | None
    horizon_years: int
    horizon_net_benefit: float | None
    roi_pct: float | None
    roi_status: str
    payback_months: float | None
    payback_status: str
    max_implementation_cost_within_horizon: float | None
    break_even_volume_multiplier: float | None
    break_even_monthly_volume: float | None
    automation_share_configured: float | None
    automation_share_effective: float | None
    feasibility_confidence: str
    hourly_labour_cost: float | None
    realizable_savings_factor: float
    calculation_status: str
    notes: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _r(x: float | None, digits: int) -> float | None:
    return None if x is None else round(x, digits)


def compute_financials(opp: Opportunity, config: PrioritizationConfig, metrics: Mapping[str, float | None],
                       scenario: Scenario, claims: list[ResolvedClaim] | None = None) -> FinancialResult:
    fin: FinancialAssumptions = config.financial
    claims = resolve_claims(config, metrics) if claims is None else claims
    baselines = pool_baselines(config, metrics, scenario.minutes_multiplier)
    notes: list[str] = []
    volume = _metric(metrics, opp.volume_metric)
    if opp.volume_metric is None or volume is None:
        notes.append("transaction volume not measured")

    mine = [c for c in claims if c.opportunity_id == opp.opportunity_id]
    current: float | None = 0.0
    if not mine:
        notes.append("no effort pool claimed: no manual hours attributed")
    for c in mine:
        b = baselines[c.pool_id]
        if c.share is None:
            current = None
            notes.append(f"share metric {c.share_metric} missing")
        elif b.baseline_hours_per_month is None:
            current = None
            notes.append(f"{c.pool_id}: {b.missing_reason}")
        elif current is not None:
            current += c.share * b.baseline_hours_per_month

    effective: float | None = None
    if opp.automation_share is None:
        notes.append("automation share not estimated")
    else:
        adj = scenario.confidence_adjustment[opp.feasibility_confidence]
        effective = min(opp.automation_share * scenario.automation_share_multiplier * adj,
                        scenario.max_automation_share)
        if adj != 1.0:
            notes.append(f"automation share x{adj:g} for {opp.feasibility_confidence} feasibility confidence")

    hourly = None if fin.hourly_labour_cost is None else fin.hourly_labour_cost * scenario.hourly_labour_cost_multiplier
    factor = fin.realizable_savings_factor if scenario.realizable_savings_factor is None \
        else scenario.realizable_savings_factor
    impl = None if opp.implementation_cost_eur is None \
        else opp.implementation_cost_eur * scenario.implementation_cost_multiplier
    recurring = None if opp.recurring_cost_eur_per_year is None \
        else opp.recurring_cost_eur_per_year * scenario.recurring_cost_multiplier
    if impl is None or recurring is None:
        notes.append("missing cost assumption")
    if hourly is None:
        notes.append("missing hourly labour cost")

    m = fin.months_per_year
    if current is None or effective is None:
        automated = saved = annual_hours = fte = avoidance = gross = None
        status = "missing_labour_estimate"
    else:
        automated = current * (1.0 - effective)
        saved = current - automated
        annual_hours = saved * m
        fte = annual_hours / fin.productive_hours_per_fte
        avoidance = None if hourly is None else annual_hours * hourly
        gross = None if hourly is None else annual_hours * hourly * factor
        status = "complete" if (impl is not None and recurring is not None and gross is not None) else "partial"
        if gross is None:
            status = "missing_labour_estimate"
    net = None if (gross is None or recurring is None) else gross - recurring
    roi, roi_status = roi_percent(gross, recurring, impl)
    pay, pay_status = payback_months(impl, net, fin.payback_horizon_months, m)
    max_cost, multiplier = break_even(gross, recurring, impl, fin.payback_horizon_months, m)
    if status == "complete" and net is not None and net <= 0:
        notes.append("benefit does not cover recurring cost: no payback at measured volume")
    first_year = None if (net is None or impl is None) else net - impl
    horizon = None if (net is None or impl is None) else net * fin.analysis_horizon_years - impl
    return FinancialResult(
        opportunity_id=opp.opportunity_id, scenario=scenario.name, currency=fin.currency,
        monthly_transaction_volume=_r(volume, HOUR_DECIMALS),
        current_manual_hours_per_month=_r(current, HOUR_DECIMALS),
        automated_hours_per_month=_r(automated, HOUR_DECIMALS),
        monthly_hours_saved=_r(saved, HOUR_DECIMALS), annual_hours_saved=_r(annual_hours, HOUR_DECIMALS),
        capacity_released_fte=_r(fte, HOUR_DECIMALS),
        potential_cost_avoidance=_r(avoidance, MONEY_DECIMALS), annual_gross_benefit=_r(gross, MONEY_DECIMALS),
        annual_recurring_cost=_r(recurring, MONEY_DECIMALS), net_annual_benefit=_r(net, MONEY_DECIMALS),
        implementation_cost=_r(impl, MONEY_DECIMALS), first_year_net_benefit=_r(first_year, MONEY_DECIMALS),
        horizon_years=fin.analysis_horizon_years, horizon_net_benefit=_r(horizon, MONEY_DECIMALS),
        roi_pct=roi, roi_status=roi_status, payback_months=pay, payback_status=pay_status,
        max_implementation_cost_within_horizon=max_cost, break_even_volume_multiplier=multiplier,
        break_even_monthly_volume=None if (multiplier is None or volume is None) else round(multiplier * volume, 2),
        automation_share_configured=opp.automation_share, automation_share_effective=_r(effective, 6),
        feasibility_confidence=opp.feasibility_confidence, hourly_labour_cost=hourly,
        realizable_savings_factor=factor, calculation_status=status, notes="; ".join(notes))


def run_scenarios(config: PrioritizationConfig, metrics: Mapping[str, float | None]) -> list[FinancialResult]:
    claims = resolve_claims(config, metrics)
    return [compute_financials(opp, config, metrics, scenario, claims)
            for scenario in config.scenarios for opp in config.enabled_opportunities]


FINANCIAL_DRIVERS: tuple[tuple[str, str], ...] = (
    ("hourly_labour_cost", "Hourly labour cost"),
    ("realizable_savings_factor", "Realizable savings factor"),
    ("handling_minutes", "Handling minutes per unit (all pools)"),
    ("automation_share", "Automation share"),
    ("implementation_cost", "Initial implementation cost"),
    ("recurring_cost", "Annual recurring cost"),
)


def _shifted(base: Scenario, driver: str, factor: float, default_factor: float) -> Scenario:
    if driver == "hourly_labour_cost":
        return base.model_copy(update={"hourly_labour_cost_multiplier": base.hourly_labour_cost_multiplier * factor})
    if driver == "realizable_savings_factor":
        current = default_factor if base.realizable_savings_factor is None else base.realizable_savings_factor
        return base.model_copy(update={"realizable_savings_factor": min(1.0, current * factor)})
    if driver == "handling_minutes":
        return base.model_copy(update={"minutes_multiplier": base.minutes_multiplier * factor})
    if driver == "automation_share":
        return base.model_copy(update={"automation_share_multiplier": base.automation_share_multiplier * factor})
    if driver == "implementation_cost":
        return base.model_copy(update={"implementation_cost_multiplier": base.implementation_cost_multiplier * factor})
    if driver == "recurring_cost":
        return base.model_copy(update={"recurring_cost_multiplier": base.recurring_cost_multiplier * factor})
    raise KeyError(driver)


def financial_sensitivity(config: PrioritizationConfig, metrics: Mapping[str, float | None]
                          ) -> list[dict[str, object]]:
    """One-way sensitivity of the base scenario: each driver -step / +step, others unchanged."""
    base = config.scenario("base")
    step = config.financial_sensitivity_step
    claims = resolve_claims(config, metrics)
    rows: list[dict[str, object]] = []
    for opp in config.enabled_opportunities:
        b = compute_financials(opp, config, metrics, base, claims)
        for driver, label in FINANCIAL_DRIVERS:
            for direction, factor in (("low", 1 - step), ("high", 1 + step)):
                r = compute_financials(opp, config, metrics,
                                       _shifted(base, driver, factor, config.financial.realizable_savings_factor),
                                       claims)
                rows.append({
                    "opportunity_id": opp.opportunity_id, "driver": driver, "driver_label": label,
                    "direction": direction, "factor": round(factor, 4),
                    "net_annual_benefit": r.net_annual_benefit, "base_net_annual_benefit": b.net_annual_benefit,
                    "net_annual_benefit_change": None if (r.net_annual_benefit is None or b.net_annual_benefit is None)
                    else round(r.net_annual_benefit - b.net_annual_benefit, 2),
                    "roi_pct": r.roi_pct, "base_roi_pct": b.roi_pct,
                    "roi_pct_change": None if (r.roi_pct is None or b.roi_pct is None)
                    else round(r.roi_pct - b.roi_pct, 2),
                    "payback_months": r.payback_months, "payback_status": r.payback_status,
                    "currency": config.financial.currency,
                })
    return rows
