-- =============================================================================
-- Gold: descriptive activity statistics over the recorded process events.
-- These are counts and averages of recorded events only. They are NOT process
-- discovery (no process model, variants or bottleneck analysis; that is Stage 3).
-- hours_since_previous_event = time since the previous event of the same case.
-- =============================================================================

-- dataset: gold.activity_statistics
-- description: Frequency, invoice coverage, outcome and performer mix, repeats and average time since the previous event, per activity.
-- grain: one row per activity
CREATE OR REPLACE TABLE gold.activity_statistics AS
SELECT
    activity,
    count(*)                                                                  AS event_count,
    count(DISTINCT invoice_id)                                                AS invoice_count,
    round(count(*) * 1.0 / count(DISTINCT invoice_id), 3)                     AS events_per_invoice,
    round(count(DISTINCT invoice_id) * 1.0 / (SELECT count(*) FROM silver.invoices), 4)
                                                                              AS share_of_invoices,
    count(CASE WHEN is_repeat_activity THEN 1 END)                       AS repeat_event_count,
    count(DISTINCT CASE WHEN is_repeat_activity THEN invoice_id END)          AS invoices_with_repeat,
    count(CASE WHEN outcome = 'completed' THEN 1 END)                    AS outcome_completed,
    count(CASE WHEN outcome = 'approved' THEN 1 END)                     AS outcome_approved,
    count(CASE WHEN outcome = 'rejected' THEN 1 END)                     AS outcome_rejected,
    count(CASE WHEN outcome = 'on_hold' THEN 1 END)                      AS outcome_on_hold,
    count(CASE WHEN outcome = 'failed' THEN 1 END)                       AS outcome_failed,
    count(CASE WHEN is_manual THEN 1 END)                                AS manual_event_count,
    count(CASE WHEN is_system THEN 1 END)                                AS system_event_count,
    count(CASE WHEN role = 'Supplier' THEN 1 END)                        AS supplier_event_count,
    count(DISTINCT department_id)                                             AS department_count,
    round(avg(hours_since_previous_event), 2)                                 AS avg_hours_since_previous_event,
    round(percentile_cont(0.5) WITHIN GROUP (ORDER BY hours_since_previous_event), 2)
                                                                              AS median_hours_since_previous_event,
    min(event_timestamp)                                                      AS first_event_at,
    max(event_timestamp)                                                      AS last_event_at
FROM silver.process_events
GROUP BY activity;

-- dataset: gold.activity_monthly
-- description: Events and invoices per activity and calendar month of the event.
-- grain: one row per activity and event month
CREATE OR REPLACE TABLE gold.activity_monthly AS
SELECT
    activity,
    CAST(date_trunc('month', event_timestamp) AS DATE)                        AS event_month,
    count(*)                                                                  AS event_count,
    count(DISTINCT invoice_id)                                                AS invoice_count,
    count(CASE WHEN is_manual THEN 1 END)                                AS manual_event_count
FROM silver.process_events
GROUP BY activity, CAST(date_trunc('month', event_timestamp) AS DATE);

-- dataset: gold.activity_department
-- description: Distribution of each activity's events across departments and performer roles.
-- grain: one row per activity, department and role
CREATE OR REPLACE TABLE gold.activity_department AS
SELECT
    p.activity,
    p.department_id,
    d.name                                                                    AS department_name,
    p.role,
    count(*)                                                                  AS event_count,
    count(DISTINCT p.invoice_id)                                              AS invoice_count
FROM silver.process_events p
LEFT JOIN silver.departments d ON d.department_id = p.department_id
GROUP BY p.activity, p.department_id, d.name, p.role;
