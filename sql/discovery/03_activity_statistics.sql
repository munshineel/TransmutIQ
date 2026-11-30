-- =============================================================================
-- Stage 3 Gold: activity statistics over the mined event log (operational events
-- plus accepted, non-duplicate extracted events with precise timestamps).
-- hours_since_previous_event = time since the previous event of the same case:
-- an observed inter-event time, i.e. an upper bound on waiting time, never active work time.
-- =============================================================================

-- dataset: gold.process_activity_statistics
-- description: Per activity: events, cases, share of cases, repeats, provenance split, performer split and inter-event time statistics.
-- grain: one row per activity
CREATE OR REPLACE TABLE gold.process_activity_statistics AS
SELECT
    activity,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count,
    round(count(DISTINCT case_id) * 1.0 / (SELECT count(DISTINCT case_id) FROM gold.process_event_log), 4)
                                                                              AS share_of_cases,
    round(count(*) * 1.0 / count(DISTINCT case_id), 3)                        AS events_per_case,
    count(CASE WHEN is_repeat_activity THEN 1 END)                            AS repeat_event_count,
    count(DISTINCT CASE WHEN is_repeat_activity THEN case_id END)             AS cases_with_repeat,
    count(CASE WHEN source_type = 'process_event' THEN 1 END)                 AS operational_event_count,
    count(CASE WHEN source_type = 'email' THEN 1 END)                         AS email_event_count,
    count(CASE WHEN source_type = 'support_ticket' THEN 1 END)                AS ticket_event_count,
    count(CASE WHEN performer_type = 'employee' THEN 1 END)                   AS employee_event_count,
    count(CASE WHEN performer_type = 'system' THEN 1 END)                     AS system_event_count,
    count(CASE WHEN performer_type = 'supplier' THEN 1 END)                   AS supplier_event_count,
    count(DISTINCT department_id)                                             AS department_count,
    round(median(hours_since_previous_event), 2)                              AS median_hours_since_previous_event,
    round(quantile_cont(hours_since_previous_event, 0.9), 2)                  AS p90_hours_since_previous_event,
    min(event_timestamp)                                                      AS first_event_at,
    max(event_timestamp)                                                      AS last_event_at
FROM gold.process_event_log
GROUP BY activity;

-- dataset: gold.process_activity_monthly
-- description: Events and cases per activity and calendar month of the event.
-- grain: one row per activity and event month
CREATE OR REPLACE TABLE gold.process_activity_monthly AS
SELECT
    activity,
    event_month,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count,
    count(CASE WHEN performer_type = 'employee' THEN 1 END)                   AS employee_event_count
FROM gold.process_event_log
GROUP BY activity, event_month;

-- dataset: gold.process_activity_department
-- description: Events, cases, repeats and inter-event time per activity, department and performer type.
-- grain: one row per activity, department and performer type
CREATE OR REPLACE TABLE gold.process_activity_department AS
SELECT
    activity,
    coalesce(department_id, 'UNKNOWN')                                        AS department_id,
    coalesce(department_name, 'Unknown')                                      AS department_name,
    performer_type,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count,
    count(CASE WHEN is_repeat_activity THEN 1 END)                            AS repeat_event_count,
    round(median(hours_since_previous_event), 2)                              AS median_hours_since_previous_event
FROM gold.process_event_log
GROUP BY activity, coalesce(department_id, 'UNKNOWN'), coalesce(department_name, 'Unknown'), performer_type;

-- dataset: gold.process_activity_outcomes
-- description: Outcome distribution per activity (completed, approved, rejected, on_hold, failed, requested, informational).
-- grain: one row per activity and outcome
CREATE OR REPLACE TABLE gold.process_activity_outcomes AS
SELECT
    activity,
    outcome,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count,
    round(count(*) * 1.0 / sum(count(*)) OVER (PARTITION BY activity), 4)     AS share_within_activity
FROM gold.process_event_log
GROUP BY activity, outcome;

-- dataset: gold.process_activity_supplier_category
-- description: Events and cases per activity and supplier category (from silver.suppliers).
-- grain: one row per activity and supplier category
CREATE OR REPLACE TABLE gold.process_activity_supplier_category AS
SELECT
    activity,
    coalesce(supplier_category, 'unknown')                                    AS supplier_category,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count
FROM gold.process_event_log
GROUP BY activity, coalesce(supplier_category, 'unknown');

-- dataset: gold.process_department_summary
-- description: Department-level processing behaviour: events, cases, activities, employee share, repeats and inter-event time.
-- grain: one row per department (department_id)
CREATE OR REPLACE TABLE gold.process_department_summary AS
SELECT
    coalesce(department_id, 'UNKNOWN')                                        AS department_id,
    coalesce(department_name, 'Unknown')                                      AS department_name,
    count(*)                                                                  AS event_count,
    count(DISTINCT case_id)                                                   AS case_count,
    count(DISTINCT activity)                                                  AS activity_count,
    count(DISTINCT employee_id)                                               AS employee_count,
    round(count(CASE WHEN performer_type = 'employee' THEN 1 END) * 1.0 / count(*), 4)
                                                                              AS employee_event_share,
    count(CASE WHEN is_repeat_activity THEN 1 END)                            AS repeat_event_count,
    count(CASE WHEN source_type <> 'process_event' THEN 1 END)                AS extracted_event_count,
    round(median(hours_since_previous_event), 2)                              AS median_hours_since_previous_event,
    round(quantile_cont(hours_since_previous_event, 0.9), 2)                  AS p90_hours_since_previous_event
FROM gold.process_event_log
GROUP BY coalesce(department_id, 'UNKNOWN'), coalesce(department_name, 'Unknown');
