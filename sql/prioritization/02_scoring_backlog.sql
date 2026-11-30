-- =============================================================================
-- Stage 4 Gold: opportunity scores and the ranked automation backlog.
--
-- Inputs: staging schema `prioritization`, written by transmutiq.prioritization.pipeline
-- from measured metrics (gold.automation_metric_library, gold.process_bottlenecks) and the
-- documented configuration. The priority score is the weighted mean of nine 0-100
-- dimension scores; the rank is computed here with rank() over the score (ties share a
-- rank), never assigned by hand.
-- Tiers:  A  score >= tier_a_min_score   B  score >= tier_b_min_score   C  otherwise
-- Recommendation (rule, see docs/methodology/AUTOMATION_SCORING_METHODOLOGY.md):
--   missing evidence or cost              -> 'Collect evidence before deciding'
--   base payback within horizon, tier A/B -> 'Implement: pays back within horizon'
--   base payback within horizon, tier C   -> 'Implement opportunistically'
--   base payback beyond horizon           -> 'Plan: pays back after the horizon'
--   no payback, tier A                    -> 'Design now, justify by volume, risk control or shared platform'
--   no payback, tier B                    -> 'Bundle with higher-ranked opportunities'
--   no payback, tier C                    -> 'Defer'
-- =============================================================================

-- dataset: gold.automation_effort_pool_allocation
-- description: Measured manual-effort pools (volume x assumed minutes) and the share each pool is claimed by opportunities; claimed shares never exceed 100 %, so savings are not double counted.
-- grain: one row per pool_id
CREATE OR REPLACE TABLE gold.automation_effort_pool_allocation AS
SELECT pool_id, pool_name, description, volume_metric, volume_per_month, minutes_per_unit, minutes_basis,
       baseline_hours_per_month, claimed_share, unclaimed_share, claimed_hours_per_month,
       claiming_opportunities, missing_reason
FROM prioritization.pool_allocation;

-- dataset: gold.automation_opportunity_scores
-- description: Per opportunity and scoring dimension: raw value and unit, evidence type (measured/derived/estimated/missing) and source, normalisation, 0-100 score, weight and weighted contribution.
-- grain: one row per opportunity_id and dimension
CREATE OR REPLACE TABLE gold.automation_opportunity_scores AS
SELECT
    d.opportunity_id,
    c.opportunity_name,
    d.dimension,
    d.dimension_order,
    d.raw_value,
    d.unit,
    d.evidence_type,
    d.evidence_type IN ('measured', 'derived')                                AS is_measured,
    d.evidence_source,
    d.evidence_note,
    d.normalization_method,
    d.direction,
    round(d.normalized_score, 4)                                              AS normalized_score,
    round(d.applied_score, 4)                                                 AS applied_score,
    d.imputed,
    d.weight_pct,
    round(d.effective_weight_pct, 4)                                          AS effective_weight_pct,
    round(d.weighted_contribution, 4)                                         AS weighted_contribution
FROM prioritization.dimension_scores d
JOIN prioritization.opportunity_catalogue c USING (opportunity_id);

-- dataset: gold.automation_backlog
-- description: Ranked automation backlog: priority score and rank, tier, evidence and feasibility confidence, base-scenario business case and rule-based recommendation.
-- grain: one row per opportunity_id
CREATE OR REPLACE TABLE gold.automation_backlog AS
WITH s AS (
    SELECT o.*, CAST(rank() OVER (ORDER BY o.priority_score DESC) AS INTEGER) AS priority_rank
    FROM prioritization.opportunity_scores o
),
f AS (SELECT * FROM prioritization.financial_results WHERE scenario = 'base')
SELECT
    s.priority_rank,
    s.opportunity_id,
    c.opportunity_name,
    c.description,
    c.implemented_in_stage,
    s.priority_score,
    CASE WHEN s.priority_score >= getvariable('tier_a_min_score') THEN 'A'
         WHEN s.priority_score >= getvariable('tier_b_min_score') THEN 'B' ELSE 'C' END AS priority_tier,
    s.score_coverage,
    s.evidence_quality,
    s.evidence_confidence,
    c.feasibility_confidence,
    s.missing_dimensions,
    f.currency,
    f.monthly_transaction_volume,
    f.current_manual_hours_per_month,
    f.automated_hours_per_month,
    f.monthly_hours_saved,
    f.annual_hours_saved,
    f.annual_gross_benefit,
    f.annual_recurring_cost,
    f.net_annual_benefit,
    f.implementation_cost,
    f.roi_pct,
    f.roi_status,
    f.payback_months,
    f.payback_status,
    f.break_even_volume_multiplier,
    CASE
        WHEN f.calculation_status <> 'complete' OR s.score_coverage < 0.5 THEN 'Collect evidence before deciding'
        WHEN f.payback_status IN ('within_horizon', 'immediate') AND s.priority_score >= getvariable('tier_b_min_score')
            THEN 'Implement: pays back within horizon'
        WHEN f.payback_status IN ('within_horizon', 'immediate') THEN 'Implement opportunistically'
        WHEN f.payback_status = 'beyond_horizon' THEN 'Plan: pays back after the horizon'
        WHEN s.priority_score >= getvariable('tier_a_min_score')
            THEN 'Design now, justify by volume, risk control or shared platform'
        WHEN s.priority_score >= getvariable('tier_b_min_score') THEN 'Bundle with higher-ranked opportunities'
        ELSE 'Defer'
    END                                                                       AS recommendation
FROM s
JOIN prioritization.opportunity_catalogue c USING (opportunity_id)
JOIN f USING (opportunity_id);
