-- =============================================================================
-- Stage 3 Gold: directly-follows transitions and waiting-time segments.
-- Events are instantaneous (no start/complete lifecycle), so only the *elapsed*
-- time between two observed events can be measured. It contains waiting and any
-- unrecorded work; active processing time is not observable in this log.
-- A duration is computed only when both events are in the mined log (precise,
-- validated timestamps); otherwise the observation is counted as missing.
-- =============================================================================

-- dataset: gold.process_transitions
-- description: Directly-follows transitions with frequency, cases, share of the source activity's outgoing transitions and elapsed-time statistics (hours).
-- grain: one row per from_activity and to_activity
CREATE OR REPLACE TABLE gold.process_transitions AS
SELECT
    previous_activity                                                         AS from_activity,
    activity                                                                  AS to_activity,
    count(*)                                                                  AS transition_count,
    count(DISTINCT case_id)                                                   AS case_count,
    round(count(*) * 1.0 / sum(count(*)) OVER (PARTITION BY previous_activity), 4)
                                                                              AS share_of_from_activity,
    previous_activity = activity                                              AS is_self_loop,
    round(median(hours_since_previous_event), 3)                              AS median_hours,
    round(avg(hours_since_previous_event), 3)                                 AS mean_hours,
    round(quantile_cont(hours_since_previous_event, 0.9), 3)                  AS p90_hours,
    round(min(hours_since_previous_event), 3)                                 AS min_hours,
    round(max(hours_since_previous_event), 3)                                 AS max_hours,
    round(CAST(sum(hours_since_previous_event) AS DOUBLE), 2)                 AS total_elapsed_case_hours
FROM gold.process_event_log
WHERE previous_activity IS NOT NULL
GROUP BY previous_activity, activity;

-- dataset: gold.process_waiting_times
-- description: Elapsed hours of the standard AP lifecycle segments per case (first start event to first following end event); missing end events are kept as unobserved.
-- grain: one row per segment and case with an observed start event
CREATE OR REPLACE TABLE gold.process_waiting_times AS
WITH seg(segment, start_activity, end_activity) AS (
    VALUES
        ('01_received_to_registered',          'Invoice received',   'Invoice registered'),
        ('02_registered_to_validated',         'Invoice registered', 'Invoice validated'),
        ('03_validated_to_approval_requested', 'Invoice validated',  'Approval requested'),
        ('04_approval_requested_to_completed', 'Approval requested', 'Approval completed'),
        ('05_approval_completed_to_posted',    'Approval completed', 'Invoice posted'),
        ('06_posted_to_payment_completed',     'Invoice posted',     'Payment completed'),
        ('07_received_to_payment_completed',   'Invoice received',   'Payment completed')
),
starts AS (
    SELECT s.segment, s.start_activity, s.end_activity, l.case_id, min(l.event_timestamp) AS start_at
    FROM seg s JOIN gold.process_event_log l ON l.activity = s.start_activity
    GROUP BY s.segment, s.start_activity, s.end_activity, l.case_id
),
ends AS (
    SELECT st.segment, st.case_id, min(l.event_timestamp) AS end_at
    FROM starts st
    JOIN gold.process_event_log l ON l.case_id = st.case_id AND l.activity = st.end_activity
                                  AND l.event_timestamp >= st.start_at
    GROUP BY st.segment, st.case_id
),
end_event AS (
    SELECT e.segment, e.case_id, arg_min(l.department_id, l.case_event_sequence) AS end_department_id,
           arg_min(l.employee_role, l.case_event_sequence)                       AS end_performer_role
    FROM ends e
    JOIN starts st ON st.segment = e.segment AND st.case_id = e.case_id
    JOIN gold.process_event_log l ON l.case_id = e.case_id AND l.activity = st.end_activity
                                  AND l.event_timestamp = e.end_at
    GROUP BY e.segment, e.case_id
)
SELECT
    st.segment, st.start_activity, st.end_activity, st.case_id,
    st.start_at, e.end_at,
    e.end_at IS NOT NULL                                                      AS is_observed,
    round(date_diff('second', st.start_at, e.end_at) / 3600.0, 4)             AS elapsed_hours,
    ee.end_department_id,
    ee.end_performer_role
FROM starts st
LEFT JOIN ends e ON e.segment = st.segment AND e.case_id = st.case_id
LEFT JOIN end_event ee ON ee.segment = st.segment AND ee.case_id = st.case_id;

-- dataset: gold.process_waiting_time_summary
-- description: Per lifecycle segment: cases with start, observed and missing observations, elapsed-time statistics (hours) and share above the documented threshold.
-- grain: one row per segment
CREATE OR REPLACE TABLE gold.process_waiting_time_summary AS
SELECT
    segment,
    any_value(start_activity)                                                 AS start_activity,
    any_value(end_activity)                                                   AS end_activity,
    (SELECT count(DISTINCT case_id) FROM gold.process_event_log)              AS cases_in_log,
    count(*)                                                                  AS cases_with_start,
    count(CASE WHEN is_observed THEN 1 END)                                   AS cases_observed,
    count(CASE WHEN NOT is_observed THEN 1 END)                               AS cases_missing_end,
    round(median(elapsed_hours), 2)                                           AS median_elapsed_hours,
    round(avg(elapsed_hours), 2)                                              AS mean_elapsed_hours,
    round(quantile_cont(elapsed_hours, 0.75), 2)                              AS p75_elapsed_hours,
    round(quantile_cont(elapsed_hours, 0.9), 2)                               AS p90_elapsed_hours,
    round(max(elapsed_hours), 2)                                              AS max_elapsed_hours,
    getvariable('bottleneck_threshold_hours')                                 AS threshold_hours,
    count(CASE WHEN elapsed_hours > getvariable('bottleneck_threshold_hours') THEN 1 END)
                                                                              AS cases_over_threshold,
    round(count(CASE WHEN elapsed_hours > getvariable('bottleneck_threshold_hours') THEN 1 END) * 1.0
          / nullif(count(CASE WHEN is_observed THEN 1 END), 0), 4)            AS share_over_threshold,
    'observed_elapsed_time'                                                   AS measure,
    FALSE                                                                     AS processing_time_observable
FROM gold.process_waiting_times
GROUP BY segment;
