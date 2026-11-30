-- =============================================================================
-- Gold: invoice lifecycle durations from operational process-event timestamps.
-- Only stages that are recorded as events are measured; a missing timestamp
-- gives a NULL duration (never imputed). Durations are in hours.
-- Milestones:
--   received   = first 'Invoice received'      registered = first 'Invoice registered'
--   validated  = last 'Invoice validated' (final validation, after any rework)
--   approved   = last 'Approval completed'     posted     = first 'Invoice posted'
--   paid       = first 'Payment completed'
-- =============================================================================

-- dataset: gold.invoice_processing_times
-- description: Lifecycle milestone timestamps and stage durations (hours) per invoice, from process events.
-- grain: one row per invoice (invoice_id)
CREATE OR REPLACE TABLE gold.invoice_processing_times AS
WITH m AS (
    SELECT
        invoice_id,
        min(CASE WHEN activity = 'Invoice received'   THEN event_timestamp END) AS received_at,
        min(CASE WHEN activity = 'Invoice registered' THEN event_timestamp END) AS registered_at,
        min(CASE WHEN activity = 'Invoice validated'  THEN event_timestamp END) AS first_validated_at,
        max(CASE WHEN activity = 'Invoice validated'  THEN event_timestamp END) AS validated_at,
        max(CASE WHEN activity = 'Approval completed' THEN event_timestamp END) AS approval_completed_at,
        min(CASE WHEN activity = 'Invoice posted'     THEN event_timestamp END) AS posted_at,
        min(CASE WHEN activity = 'Payment completed'  THEN event_timestamp END) AS payment_completed_at,
        min(event_timestamp)                                                    AS first_event_at,
        max(event_timestamp)                                                    AS last_event_at,
        count(*)                                                                AS event_count,
        count(CASE WHEN activity = 'Invoice validated' THEN 1 END)         AS validation_count,
        bool_or(activity = 'Approval requested')                                AS approval_requested
    FROM silver.process_events
    GROUP BY invoice_id
)
SELECT
    i.invoice_id,
    i.supplier_id,
    CAST(date_trunc('month', i.invoice_date) AS DATE)                           AS invoice_month,
    i.invoice_format,
    i.channel,
    m.received_at, m.registered_at, m.first_validated_at, m.validated_at, m.approval_completed_at,
    m.posted_at, m.payment_completed_at, m.first_event_at, m.last_event_at,
    coalesce(m.event_count, 0)                                                  AS event_count,
    coalesce(m.validation_count, 0)                                             AS validation_count,
    coalesce(m.validation_count, 0) > 1                                         AS has_rework,
    coalesce(m.approval_requested, FALSE)                                       AS approval_requested,
    m.payment_completed_at IS NOT NULL                                          AS is_completed_case,
    round(date_diff('second', m.received_at, m.registered_at) / 3600.0, 2)     AS receipt_to_registration_hours,
    round(date_diff('second', m.registered_at, m.validated_at) / 3600.0, 2)    AS registration_to_validation_hours,
    round(date_diff('second', m.validated_at, m.approval_completed_at) / 3600.0, 2)
                                                                                AS validation_to_approval_hours,
    round(date_diff('second', m.approval_completed_at, m.posted_at) / 3600.0, 2)
                                                                                AS approval_to_posting_hours,
    round(date_diff('second', m.validated_at, m.posted_at) / 3600.0, 2)        AS validation_to_posting_hours,
    round(date_diff('second', m.posted_at, m.payment_completed_at) / 3600.0, 2) AS posting_to_payment_hours,
    round(date_diff('second', m.received_at, m.payment_completed_at) / 3600.0, 2)
                                                                                AS receipt_to_payment_hours,
    round(date_diff('second', m.first_event_at, m.last_event_at) / 3600.0, 2)  AS total_observed_hours
FROM silver.invoices i
LEFT JOIN m ON m.invoice_id = i.invoice_id;

-- dataset: gold.processing_time_summary
-- description: Distribution of each measured lifecycle stage duration (hours) across invoices.
-- grain: one row per lifecycle stage
CREATE OR REPLACE TABLE gold.processing_time_summary AS
WITH d AS (
    SELECT 1 AS stage_order, 'receipt_to_registration' AS stage, receipt_to_registration_hours AS hours FROM gold.invoice_processing_times
    UNION ALL SELECT 2, 'registration_to_validation', registration_to_validation_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 3, 'validation_to_approval', validation_to_approval_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 4, 'approval_to_posting', approval_to_posting_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 5, 'validation_to_posting', validation_to_posting_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 6, 'posting_to_payment', posting_to_payment_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 7, 'receipt_to_payment', receipt_to_payment_hours FROM gold.invoice_processing_times
    UNION ALL SELECT 8, 'total_observed', total_observed_hours FROM gold.invoice_processing_times
)
SELECT
    stage_order,
    stage,
    count(hours)                                                     AS invoices_measured,
    count(CASE WHEN hours IS NULL THEN 1 END)                   AS invoices_not_measurable,
    round(avg(hours), 2)                                             AS avg_hours,
    round(percentile_cont(0.5) WITHIN GROUP (ORDER BY hours), 2)     AS median_hours,
    round(percentile_cont(0.9) WITHIN GROUP (ORDER BY hours), 2)     AS p90_hours,
    round(min(hours), 2)                                             AS min_hours,
    round(max(hours), 2)                                             AS max_hours
FROM d
GROUP BY stage_order, stage;
