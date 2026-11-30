-- =============================================================================
-- Stage 3 Gold: observable process deviations and missing-event indicators.
-- indicator_class:
--   observable_deviation     the recorded sequence itself shows the pattern
--   missing_event_indicator  an expected event is not in the log; the activity may
--                            still have happened outside the recorded systems, so
--                            this is an indicator, not proof of a control failure
-- The long-gap threshold is the SQL variable long_gap_hours; a gap must also exceed
-- the 95th percentile of its own transition.
-- =============================================================================

-- dataset: gold.process_deviations
-- description: One row per detected deviation or missing-event indicator with the case, triggering event (if any), indicator class and a factual detail.
-- grain: one row per case, deviation type and triggering event
CREATE OR REPLACE TABLE gold.process_deviations AS
WITH l AS (SELECT * FROM gold.process_event_log),
firsts AS (
    SELECT case_id,
           min(CASE WHEN activity = 'Invoice validated' THEN event_timestamp END) AS first_validated_at,
           min(CASE WHEN activity = 'Invoice posted' THEN event_timestamp END)    AS first_posted_at,
           min(CASE WHEN activity = 'Payment completed' THEN event_timestamp END) AS first_paid_at,
           count(CASE WHEN activity = 'Exception detected' THEN 1 END)            AS exceptions,
           count(CASE WHEN activity = 'Supplier contacted' THEN 1 END)            AS supplier_contacts,
           bool_or(activity IN ('Payment completed', 'Invoice rejected'))         AS has_end
    FROM l GROUP BY case_id
),
p95 AS (
    SELECT previous_activity, activity, quantile_cont(hours_since_previous_event, 0.95) AS p95_hours
    FROM l WHERE previous_activity IS NOT NULL GROUP BY previous_activity, activity
),
d AS (
    SELECT l.case_id, 'approval_before_validation' AS deviation_type, 'observable_deviation' AS indicator_class,
           l.event_id, l.event_timestamp,
           'Approval completed before the first recorded invoice validation' AS detail
    FROM l JOIN firsts f USING (case_id)
    WHERE l.activity = 'Approval completed' AND (f.first_validated_at IS NULL OR l.event_timestamp < f.first_validated_at)
    UNION ALL
    SELECT l.case_id, 'payment_without_prior_posting', 'missing_event_indicator', l.event_id, l.event_timestamp,
           'Payment completed without an observable earlier Invoice posted event'
    FROM l JOIN firsts f USING (case_id)
    WHERE l.activity = 'Payment completed' AND (f.first_posted_at IS NULL OR f.first_posted_at > l.event_timestamp)
    UNION ALL
    SELECT l.case_id, 'posting_without_prior_validation', 'missing_event_indicator', l.event_id, l.event_timestamp,
           'Invoice posted without an observable earlier Invoice validated event'
    FROM l JOIN firsts f USING (case_id)
    WHERE l.activity = 'Invoice posted' AND (f.first_validated_at IS NULL OR f.first_validated_at > l.event_timestamp)
    UNION ALL
    SELECT l.case_id, 'activity_after_payment', 'observable_deviation', l.event_id, l.event_timestamp,
           l.activity || ' recorded after Payment completed'
    FROM l JOIN firsts f USING (case_id)
    WHERE f.first_paid_at IS NOT NULL AND l.event_timestamp > f.first_paid_at
      AND l.activity NOT IN ('Payment completed', 'Payment status requested', 'Payment status provided',
                             'Payment reminder received', 'Duplicate invoice notified')
    UNION ALL
    SELECT f.case_id, 'repeated_exception_handling', 'observable_deviation', NULL, NULL,
           CAST(f.exceptions AS VARCHAR) || ' Exception detected events in one case'
    FROM firsts f WHERE f.exceptions >= 2
    UNION ALL
    SELECT f.case_id, 'repeated_supplier_contact', 'observable_deviation', NULL, NULL,
           CAST(f.supplier_contacts AS VARCHAR) || ' Supplier contacted events in one case'
    FROM firsts f WHERE f.supplier_contacts >= 2
    UNION ALL
    SELECT l.case_id, 'long_gap', 'observable_deviation', l.event_id, l.event_timestamp,
           printf('%.1f h between %s and %s (transition P95 %.1f h)', l.hours_since_previous_event,
                  l.previous_activity, l.activity, p.p95_hours)
    FROM l JOIN p95 p ON p.previous_activity = l.previous_activity AND p.activity = l.activity
    WHERE l.hours_since_previous_event > getvariable('long_gap_hours') AND l.hours_since_previous_event > p.p95_hours
    UNION ALL
    SELECT l.case_id, 'supplier_payment_chase', 'observable_deviation', l.event_id, l.event_timestamp,
           l.activity || ' (from ' || l.source_type || ' ' || l.source_record_id || ')'
    FROM l WHERE l.activity IN ('Payment status requested', 'Payment reminder received')
    UNION ALL
    SELECT l.case_id, 'approval_escalation', 'observable_deviation', l.event_id, l.event_timestamp,
           l.activity || ' (from ' || l.source_type || ')'
    FROM l WHERE l.activity IN ('Approval escalated', 'Approval delay reported')
    UNION ALL
    SELECT c.case_id, 'case_not_started_by_receipt', 'missing_event_indicator', NULL, c.first_event_at,
           'First observed activity is ' || c.first_activity
    FROM gold.process_cases c WHERE c.first_activity <> 'Invoice received'
    UNION ALL
    SELECT f.case_id, 'no_end_event_at_snapshot', 'missing_event_indicator', NULL, NULL,
           'Neither Payment completed nor Invoice rejected is observed (open or incomplete case)'
    FROM firsts f WHERE NOT f.has_end
)
SELECT * FROM d;

-- dataset: gold.process_deviation_summary
-- description: Deviation and missing-event indicator counts per type with affected cases and share of all cases.
-- grain: one row per deviation type
CREATE OR REPLACE TABLE gold.process_deviation_summary AS
SELECT
    deviation_type,
    any_value(indicator_class)                                                AS indicator_class,
    count(*)                                                                  AS occurrences,
    count(DISTINCT case_id)                                                   AS case_count,
    round(count(DISTINCT case_id) * 1.0 / (SELECT count(DISTINCT case_id) FROM gold.process_event_log), 4)
                                                                              AS share_of_cases
FROM gold.process_deviations
GROUP BY deviation_type;
