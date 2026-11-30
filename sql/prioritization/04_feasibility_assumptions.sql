-- =============================================================================
-- Stage 4 Gold: feasibility assessment and the full register of scoring assumptions.
-- Feasibility, complexity, automation shares and costs are expert / planning estimates
-- (evidence_type 'assumption' or 'configuration'); standardisation is measured.
-- =============================================================================

-- dataset: gold.automation_feasibility_assessment
-- description: Feasibility view per opportunity: estimated feasibility, confidence, complexity, automation share and approach next to the measured standardisation and error evidence.
-- grain: one row per opportunity_id
CREATE OR REPLACE TABLE gold.automation_feasibility_assessment AS
WITH dim AS (
    SELECT opportunity_id,
           max(CASE WHEN dimension = 'standardization' THEN raw_value END)        AS standardization_measured,
           max(CASE WHEN dimension = 'standardization' THEN normalized_score END) AS standardization_score,
           max(CASE WHEN dimension = 'automation_feasibility' THEN normalized_score END) AS feasibility_score,
           max(CASE WHEN dimension = 'implementation_complexity' THEN normalized_score END) AS complexity_score,
           max(CASE WHEN dimension = 'error_rate' THEN raw_value END)             AS error_rate_measured,
           max(CASE WHEN dimension = 'rework_rate' THEN raw_value END)            AS rework_rate_measured
    FROM prioritization.dimension_scores GROUP BY opportunity_id
)
SELECT
    c.opportunity_id,
    c.opportunity_name,
    c.automation_approach,
    c.implemented_in_stage,
    c.automation_feasibility                                                  AS automation_feasibility_1_to_5,
    c.feasibility_confidence,
    c.implementation_complexity                                               AS implementation_complexity_1_to_5,
    c.automation_share                                                        AS automation_share_estimated,
    f.automation_share_effective                                              AS automation_share_effective_base,
    dim.standardization_measured,
    dim.error_rate_measured,
    dim.rework_rate_measured,
    dim.feasibility_score,
    dim.complexity_score,
    dim.standardization_score,
    round((coalesce(dim.feasibility_score, 0) + coalesce(dim.complexity_score, 0) + coalesce(dim.standardization_score, 0))
          / nullif((dim.feasibility_score IS NOT NULL)::INTEGER + (dim.complexity_score IS NOT NULL)::INTEGER
                   + (dim.standardization_score IS NOT NULL)::INTEGER, 0), 2) AS readiness_index,
    c.bottleneck_items,
    c.assumption_notes
FROM prioritization.opportunity_catalogue c
JOIN dim USING (opportunity_id)
LEFT JOIN prioritization.financial_results f ON f.opportunity_id = c.opportunity_id AND f.scenario = 'base'
WHERE c.enabled;

-- dataset: gold.automation_scoring_assumptions
-- description: Register of every configured input (weights, normalisation, scoring rules, financial assumptions, scenario multipliers, handling minutes, pool claims, opportunity estimates and costs) with unit, evidence type and basis.
-- grain: one row per assumption_id
CREATE OR REPLACE TABLE gold.automation_scoring_assumptions AS
SELECT assumption_id, category, opportunity_id, parameter, value_numeric, value_text, unit, evidence_type, basis
FROM prioritization.assumptions;
