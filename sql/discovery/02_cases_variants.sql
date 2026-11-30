-- =============================================================================
-- Stage 3 Gold: process variants and case summaries.
-- A variant is the exact sequence of activities of a case in the mined event log
-- (same order as gold.process_event_log), joined with ' -> '. The pm4py variant
-- computation must give the same variants and counts (checked by the pipeline).
-- Throughput = last event minus first event of the case (observed elapsed time,
-- not active processing time).
-- =============================================================================

-- dataset: gold.process_variants
-- description: Discovered process variants with frequency, share of cases, cumulative share, rework/exception/extracted-event flags and throughput statistics.
-- grain: one row per variant (variant_id)
CREATE OR REPLACE TABLE gold.process_variants AS
WITH c AS (
    SELECT
        case_id,
        string_agg(activity, ' -> ' ORDER BY case_event_sequence)                AS variant,
        count(*)                                                                 AS event_count,
        bool_or(is_repeat_activity)                                              AS has_rework,
        bool_or(exception_category IS NOT NULL OR activity = 'Exception detected') AS has_exception,
        bool_or(source_type <> 'process_event')                                  AS has_extracted_events,
        date_diff('second', min(event_timestamp), max(event_timestamp)) / 3600.0 AS throughput_hours
    FROM gold.process_event_log
    GROUP BY case_id
),
v AS (
    SELECT
        variant,
        count(*)                                                                 AS case_count,
        max(event_count)                                                         AS activity_count,
        bool_or(has_rework)                                                      AS has_rework,
        bool_or(has_exception)                                                   AS has_exception,
        bool_or(has_extracted_events)                                            AS has_extracted_events,
        round(median(throughput_hours), 2)                                       AS median_throughput_hours,
        round(avg(throughput_hours), 2)                                          AS mean_throughput_hours,
        round(quantile_cont(throughput_hours, 0.9), 2)                           AS p90_throughput_hours,
        min(case_id)                                                             AS example_case_id
    FROM c
    GROUP BY variant
),
r AS (
    SELECT
        v.*,
        row_number() OVER (ORDER BY case_count DESC, variant)                    AS variant_rank,
        (SELECT count(*) FROM c)                                                 AS total_cases
    FROM v
)
SELECT
    printf('V%03d', variant_rank)                                                AS variant_id,
    variant_rank,
    variant,
    activity_count,
    case_count,
    round(case_count * 1.0 / total_cases, 4)                                     AS share_of_cases,
    round(sum(case_count) OVER (ORDER BY variant_rank) * 1.0 / total_cases, 4)    AS cumulative_share_of_cases,
    case_count * 1.0 / total_cases < getvariable('unusual_variant_max_share')     AS is_unusual,
    has_rework,
    has_exception,
    has_extracted_events,
    median_throughput_hours,
    mean_throughput_hours,
    p90_throughput_hours,
    example_case_id
FROM r;

-- dataset: gold.process_cases
-- description: One summary row per case of the mined log: variant, events, rework, exceptions, extracted events, throughput and observed status.
-- grain: one row per case (case_id)
CREATE OR REPLACE TABLE gold.process_cases AS
WITH c AS (
    SELECT
        case_id,
        any_value(invoice_id)                                                    AS invoice_id,
        any_value(supplier_id)                                                   AS supplier_id,
        any_value(supplier_category)                                             AS supplier_category,
        string_agg(activity, ' -> ' ORDER BY case_event_sequence)                AS variant,
        count(*)                                                                 AS event_count,
        count(DISTINCT activity)                                                 AS distinct_activity_count,
        count(CASE WHEN is_repeat_activity THEN 1 END)                           AS repeat_event_count,
        count(CASE WHEN source_type <> 'process_event' THEN 1 END)               AS extracted_event_count,
        count(CASE WHEN performer_type = 'employee' THEN 1 END)                  AS employee_event_count,
        bool_or(exception_category IS NOT NULL OR activity = 'Exception detected') AS has_exception,
        string_agg(DISTINCT exception_category, ', ' ORDER BY exception_category) AS exception_categories,
        min(event_timestamp)                                                     AS first_event_at,
        max(event_timestamp)                                                     AS last_event_at,
        arg_min(activity, case_event_sequence)                                   AS first_activity,
        arg_max(activity, case_event_sequence)                                   AS last_activity,
        bool_or(activity = 'Payment completed')                                  AS has_payment_completed,
        bool_or(activity = 'Invoice rejected')                                   AS has_invoice_rejected,
        count(CASE WHEN activity IN ('Payment status requested', 'Payment reminder received') THEN 1 END)
                                                                                 AS supplier_payment_chases
    FROM gold.process_event_log
    GROUP BY case_id
)
SELECT
    c.case_id, c.invoice_id, c.supplier_id, c.supplier_category,
    v.variant_id,
    c.event_count, c.distinct_activity_count, c.repeat_event_count, c.repeat_event_count > 0 AS has_rework,
    c.extracted_event_count, c.employee_event_count, c.has_exception, c.exception_categories,
    c.supplier_payment_chases,
    c.first_activity, c.last_activity, c.first_event_at, c.last_event_at,
    round(date_diff('second', c.first_event_at, c.last_event_at) / 3600.0, 2)   AS throughput_hours,
    CASE WHEN c.has_payment_completed THEN 'paid'
         WHEN c.has_invoice_rejected THEN 'rejected'
         ELSE 'open_or_incomplete' END                                           AS observed_case_status
FROM c
JOIN gold.process_variants v ON v.variant = c.variant;
