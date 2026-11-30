-- =============================================================================
-- Stage 4 Gold: sensitivity analysis.
--   weight sensitivity     each weight +/- step points (others rescaled to keep 100 %), plus equal weights;
--                          scores and ranks recomputed from the same evidence
--   financial sensitivity  one-way +/- step (default 20 %) on each financial driver of the base scenario
-- =============================================================================

-- dataset: gold.automation_weight_sensitivity
-- description: Priority score and rank of every opportunity under alternative weightings (each dimension +/- step points, equal weights), with the rank change against the configured weights.
-- grain: one row per weight_scenario and opportunity_id
CREATE OR REPLACE TABLE gold.automation_weight_sensitivity AS
SELECT weight_scenario, description, dimension, weight_delta_pct, opportunity_id, priority_score, priority_rank,
       baseline_score, baseline_rank, rank_change
FROM prioritization.weight_sensitivity;

-- dataset: gold.automation_financial_sensitivity
-- description: One-way sensitivity of net annual benefit, ROI and payback to each financial driver (labour cost, realizable factor, handling minutes, automation share, implementation and recurring cost) in the base scenario.
-- grain: one row per opportunity_id, driver and direction
CREATE OR REPLACE TABLE gold.automation_financial_sensitivity AS
SELECT opportunity_id, driver, driver_label, direction, factor, currency, net_annual_benefit, base_net_annual_benefit,
       net_annual_benefit_change, roi_pct, base_roi_pct, roi_pct_change, payback_months, payback_status
FROM prioritization.financial_sensitivity;
