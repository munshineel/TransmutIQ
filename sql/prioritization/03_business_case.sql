-- =============================================================================
-- Stage 4 Gold: financial business case per opportunity and scenario.
--
-- Formulas (computed in transmutiq.prioritization.financials and re-verified by the
-- Stage 4 output checks):
--   annual_hours_saved        = monthly_hours_saved x 12                        (capacity released)
--   potential_cost_avoidance  = annual_hours_saved x hourly labour cost         (if all capacity were redeployed)
--   annual_gross_benefit      = annual_hours_saved x hourly cost x realizable savings factor  (realizable savings)
--   net_annual_benefit        = annual_gross_benefit - annual_recurring_cost   (net financial benefit)
--   roi_pct                   = (gross - recurring - implementation) / implementation x 100   (first-year ROI)
--   payback_months            = implementation / (net_annual_benefit / 12); NULL with status 'no_payback' when
--                               net_annual_benefit <= 0; 0 ('immediate') when implementation cost is 0
-- Every figure is an estimate from measured synthetic volumes and documented assumptions,
-- not an achieved saving. Effort pools are claimed at most 100 % (no double counting), so
-- portfolio totals are plain sums.
-- =============================================================================

-- dataset: gold.automation_scenario_analysis
-- description: Business case of every opportunity in the conservative, base and optimistic scenarios: hours, the four benefit layers, costs, ROI, payback and break-even.
-- grain: one row per opportunity_id and scenario
CREATE OR REPLACE TABLE gold.automation_scenario_analysis AS
SELECT
    f.opportunity_id,
    c.opportunity_name,
    f.scenario,
    CAST(CASE f.scenario WHEN 'conservative' THEN 1 WHEN 'base' THEN 2 WHEN 'optimistic' THEN 3 ELSE 9 END AS INTEGER)
                                                                              AS scenario_order,
    f.currency,
    f.monthly_transaction_volume,
    f.current_manual_hours_per_month,
    f.automated_hours_per_month,
    f.monthly_hours_saved,
    f.annual_hours_saved,
    f.capacity_released_fte,
    f.potential_cost_avoidance,
    f.annual_gross_benefit,
    f.annual_recurring_cost,
    f.net_annual_benefit,
    f.implementation_cost,
    f.first_year_net_benefit,
    f.horizon_years,
    f.horizon_net_benefit,
    f.roi_pct,
    f.roi_status,
    f.payback_months,
    f.payback_status,
    f.max_implementation_cost_within_horizon,
    f.break_even_volume_multiplier,
    f.break_even_monthly_volume,
    f.automation_share_configured,
    f.automation_share_effective,
    f.feasibility_confidence,
    f.hourly_labour_cost,
    f.realizable_savings_factor,
    f.calculation_status,
    f.notes
FROM prioritization.financial_results f
JOIN prioritization.opportunity_catalogue c USING (opportunity_id);

-- dataset: gold.automation_financial_estimates
-- description: Base-scenario financial estimate per opportunity with the benefit layers kept separate: capacity released, potential cost avoidance, realizable savings, net benefit.
-- grain: one row per opportunity_id
CREATE OR REPLACE TABLE gold.automation_financial_estimates AS
SELECT
    opportunity_id, opportunity_name, currency,
    monthly_transaction_volume,
    current_manual_hours_per_month,
    automated_hours_per_month,
    monthly_hours_saved,
    annual_hours_saved,
    capacity_released_fte,
    potential_cost_avoidance,
    annual_gross_benefit                                                      AS realizable_annual_savings,
    annual_gross_benefit,
    annual_recurring_cost,
    net_annual_benefit,
    implementation_cost,
    first_year_net_benefit,
    horizon_years,
    horizon_net_benefit,
    roi_pct,
    roi_status,
    payback_months,
    payback_status,
    hourly_labour_cost,
    realizable_savings_factor,
    automation_share_effective,
    calculation_status,
    notes
FROM gold.automation_scenario_analysis
WHERE scenario = 'base';

-- dataset: gold.automation_roi_comparison
-- description: ROI, net annual benefit and payback of each opportunity side by side for the three scenarios, with the base-scenario ROI rank.
-- grain: one row per opportunity_id
CREATE OR REPLACE TABLE gold.automation_roi_comparison AS
WITH p AS (
    SELECT opportunity_id, any_value(opportunity_name) AS opportunity_name, any_value(currency) AS currency,
           max(CASE WHEN scenario = 'conservative' THEN roi_pct END)          AS roi_pct_conservative,
           max(CASE WHEN scenario = 'base' THEN roi_pct END)                  AS roi_pct_base,
           max(CASE WHEN scenario = 'optimistic' THEN roi_pct END)            AS roi_pct_optimistic,
           max(CASE WHEN scenario = 'conservative' THEN net_annual_benefit END) AS net_annual_benefit_conservative,
           max(CASE WHEN scenario = 'base' THEN net_annual_benefit END)       AS net_annual_benefit_base,
           max(CASE WHEN scenario = 'optimistic' THEN net_annual_benefit END) AS net_annual_benefit_optimistic,
           max(CASE WHEN scenario = 'base' THEN implementation_cost END)      AS implementation_cost_base,
           max(CASE WHEN scenario = 'base' THEN annual_gross_benefit END)     AS annual_gross_benefit_base,
           max(CASE WHEN scenario = 'base' THEN roi_status END)               AS roi_status_base,
           max(CASE WHEN scenario = 'base' THEN payback_status END)           AS payback_status_base,
           max(CASE WHEN scenario = 'optimistic' THEN payback_status END)     AS payback_status_optimistic
    FROM gold.automation_scenario_analysis GROUP BY opportunity_id
)
SELECT p.*,
       CAST(rank() OVER (ORDER BY roi_pct_base DESC NULLS LAST) AS INTEGER)   AS roi_rank_base,
       b.priority_rank
FROM p JOIN gold.automation_backlog b USING (opportunity_id);

-- dataset: gold.automation_payback_analysis
-- description: Payback months and status per opportunity and scenario, with the break-even view: maximum implementation cost recovered within the horizon and the volume multiplier needed to pay back within it.
-- grain: one row per opportunity_id and scenario
CREATE OR REPLACE TABLE gold.automation_payback_analysis AS
SELECT
    opportunity_id, opportunity_name, scenario, scenario_order, currency,
    implementation_cost,
    net_annual_benefit,
    round(net_annual_benefit / 12, 2)                                         AS monthly_net_recurring_benefit,
    payback_months,
    payback_status,
    getvariable('payback_horizon_months')                                     AS payback_horizon_months,
    max_implementation_cost_within_horizon,
    break_even_volume_multiplier,
    monthly_transaction_volume,
    break_even_monthly_volume,
    CASE payback_status
        WHEN 'immediate' THEN 'No investment: benefit starts immediately'
        WHEN 'within_horizon' THEN 'Pays back within the horizon'
        WHEN 'beyond_horizon' THEN 'Pays back, but after the horizon'
        WHEN 'no_payback' THEN 'Benefit does not cover the recurring cost: investment never recovered at this volume'
        WHEN 'missing_cost_assumption' THEN 'Cost assumption missing: payback not computed'
        ELSE 'Labour estimate missing: payback not computed'
    END                                                                       AS payback_explanation
FROM gold.automation_scenario_analysis;

-- dataset: gold.automation_portfolio_summary
-- description: Portfolio totals per scenario (sums are valid because effort pools are never claimed more than 100 %), with portfolio ROI, payback and the share of modelled AP manual effort addressed.
-- grain: one row per scenario
CREATE OR REPLACE TABLE gold.automation_portfolio_summary AS
WITH t AS (
    SELECT scenario, any_value(scenario_order) AS scenario_order, any_value(currency) AS currency,
           count(*) AS opportunity_count,
           round(sum(current_manual_hours_per_month), 4)  AS current_manual_hours_per_month,
           round(sum(monthly_hours_saved), 4)              AS monthly_hours_saved,
           round(sum(annual_hours_saved), 4)               AS annual_hours_saved,
           round(sum(capacity_released_fte), 4)            AS capacity_released_fte,
           round(sum(potential_cost_avoidance), 2)         AS potential_cost_avoidance,
           round(sum(annual_gross_benefit), 2)             AS annual_gross_benefit,
           round(sum(annual_recurring_cost), 2)            AS annual_recurring_cost,
           round(sum(net_annual_benefit), 2)               AS net_annual_benefit,
           round(sum(implementation_cost), 2)              AS implementation_cost,
           count(CASE WHEN payback_status IN ('within_horizon', 'immediate') THEN 1 END) AS opportunities_paying_back_within_horizon,
           count(CASE WHEN payback_status = 'no_payback' THEN 1 END)                     AS opportunities_without_payback
    FROM gold.automation_scenario_analysis GROUP BY scenario
),
pool AS (
    SELECT sum(baseline_hours_per_month) AS modelled_ap_manual_hours_per_month
    FROM gold.automation_effort_pool_allocation
)
SELECT t.*,
       round(pool.modelled_ap_manual_hours_per_month, 4)                       AS modelled_ap_manual_hours_per_month_base,
       round(CASE WHEN t.implementation_cost > 0
                  THEN (t.annual_gross_benefit - t.annual_recurring_cost - t.implementation_cost)
                       / t.implementation_cost * 100 END, 2)                   AS portfolio_roi_pct,
       round(CASE WHEN t.net_annual_benefit > 0 THEN t.implementation_cost / (t.net_annual_benefit / 12) END, 2)
                                                                               AS portfolio_payback_months
FROM t CROSS JOIN pool;
