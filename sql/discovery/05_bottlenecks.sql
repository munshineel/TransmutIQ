-- =============================================================================
-- Stage 3 Gold: bottlenecks, approval delays and exception-related delays.
-- Bottleneck indicators (thresholds are SQL variables set by the pipeline and
-- recorded in the discovery summary; defaults in DiscoveryOptions):
--   sufficient_volume   affected cases >= bottleneck_min_cases
--   long_median         median elapsed hours >= bottleneck_median_hours
--   long_tail           90th percentile elapsed hours >= bottleneck_p90_hours
--   high_exceedance     share of observations above bottleneck_threshold_hours >= bottleneck_exceed_share
--   term_driven_wait    payment step where >= term_driven_due_share of payments happen on or before the
--                       invoice due date: the wait is scheduled by payment terms, not a backlog
--   is_bottleneck       sufficient_volume AND (long_median OR (long_tail AND high_exceedance)) AND NOT term_driven_wait
-- Bottlenecks are ranked by total elapsed case-hours (cases x elapsed time), i.e.
-- the waiting volume the step accounts for. Elapsed time is not active work time.
-- share_paid_by_due_date (payment steps only) helps separate term-driven waits from delays.
-- =============================================================================

-- dataset: gold.process_bottlenecks
-- description: Transitions and lifecycle segments scored with documented bottleneck indicators (volume, median, P90, threshold exceedance) and ranked by elapsed case-hours.
-- grain: one row per scope ('transition' or 'segment') and item
CREATE OR REPLACE TABLE gold.process_bottlenecks AS
WITH t AS (
    SELECT
        'transition'                                                          AS scope,
        from_activity || ' -> ' || to_activity                                AS item,
        from_activity, to_activity,
        case_count                                                            AS affected_cases,
        transition_count                                                      AS observations,
        median_hours, p90_hours,
        total_elapsed_case_hours
    FROM gold.process_transitions
),
t_exceed AS (
    SELECT previous_activity || ' -> ' || activity                            AS item,
           count(CASE WHEN hours_since_previous_event > getvariable('bottleneck_threshold_hours') THEN 1 END) * 1.0
               / count(*)                                                     AS share_over_threshold
    FROM gold.process_event_log WHERE previous_activity IS NOT NULL
    GROUP BY previous_activity, activity
),
s AS (
    SELECT
        'segment'                                                             AS scope,
        segment                                                               AS item,
        start_activity                                                        AS from_activity,
        end_activity                                                          AS to_activity,
        count(CASE WHEN is_observed THEN 1 END)                               AS affected_cases,
        count(CASE WHEN is_observed THEN 1 END)                               AS observations,
        round(median(elapsed_hours), 3)                                       AS median_hours,
        round(quantile_cont(elapsed_hours, 0.9), 3)                           AS p90_hours,
        round(CAST(sum(elapsed_hours) AS DOUBLE), 2)                          AS total_elapsed_case_hours,
        count(CASE WHEN elapsed_hours > getvariable('bottleneck_threshold_hours') THEN 1 END) * 1.0
            / nullif(count(CASE WHEN is_observed THEN 1 END), 0)              AS share_over_threshold
    FROM gold.process_waiting_times
    WHERE segment <> '07_received_to_payment_completed'   -- end-to-end, not a step
    GROUP BY segment, start_activity, end_activity
),
u AS (
    SELECT t.*, te.share_over_threshold FROM t JOIN t_exceed te USING (item)
    UNION ALL
    SELECT * FROM s
),
-- For steps that end with a payment: share of payments made on or before the invoice due date.
-- A long wait that ends on the due date is scheduled by payment terms rather than caused by a backlog.
paid AS (
    SELECT l.case_id, l.previous_activity, l.event_timestamp AS paid_at, i.due_date
    FROM gold.process_event_log l JOIN silver.invoices i ON i.invoice_id = l.invoice_id
    WHERE l.activity = 'Payment completed'
),
due_share AS (
    SELECT previous_activity || ' -> Payment completed' AS item,
           count(CASE WHEN CAST(paid_at AS DATE) <= due_date THEN 1 END) * 1.0 / count(*) AS share_paid_by_due_date
    FROM paid GROUP BY previous_activity
    UNION ALL
    SELECT '06_posted_to_payment_completed',
           count(CASE WHEN CAST(paid_at AS DATE) <= due_date THEN 1 END) * 1.0 / count(*)
    FROM (SELECT DISTINCT ON (case_id) case_id, paid_at, due_date FROM paid ORDER BY case_id, paid_at)
),
f AS (
    SELECT
        u.*,
        affected_cases >= getvariable('bottleneck_min_cases')                 AS sufficient_volume,
        coalesce(median_hours >= getvariable('bottleneck_median_hours'), FALSE) AS long_median,
        coalesce(p90_hours >= getvariable('bottleneck_p90_hours'), FALSE)     AS long_tail,
        coalesce(share_over_threshold >= getvariable('bottleneck_exceed_share'), FALSE) AS high_exceedance,
        ds.share_paid_by_due_date
    FROM u LEFT JOIN due_share ds USING (item)
)
SELECT
    scope, item, from_activity, to_activity, affected_cases, observations,
    median_hours, p90_hours, round(share_over_threshold, 4) AS share_over_threshold,
    getvariable('bottleneck_threshold_hours')                                 AS threshold_hours,
    total_elapsed_case_hours,
    round(share_paid_by_due_date, 4)                                          AS share_paid_by_due_date,
    sufficient_volume, long_median, long_tail, high_exceedance, term_driven_wait,
    is_bottleneck,
    CASE WHEN is_bottleneck
         THEN row_number() OVER (PARTITION BY scope, is_bottleneck ORDER BY total_elapsed_case_hours DESC, item)
    END                                                                       AS bottleneck_rank
FROM (
    SELECT f.*,
           coalesce(share_paid_by_due_date >= getvariable('term_driven_due_share'), FALSE) AS term_driven_wait,
           sufficient_volume AND (long_median OR (long_tail AND high_exceedance))
               AND NOT coalesce(share_paid_by_due_date >= getvariable('term_driven_due_share'), FALSE) AS is_bottleneck
    FROM f
) g;

-- dataset: gold.process_approval_delays
-- description: Each approval completion paired with the latest preceding approval request of the same case, with elapsed hours, approver role/department and reminder/escalation evidence.
-- grain: one row per 'Approval completed' event (event_id)
CREATE OR REPLACE TABLE gold.process_approval_delays AS
WITH c AS (
    SELECT * FROM gold.process_event_log WHERE activity = 'Approval completed'
),
paired AS (
    SELECT
        c.event_id, c.case_id, c.approval_level, c.event_timestamp AS completed_at, c.employee_id AS approver_employee_id,
        c.employee_role AS approver_role, c.department_id AS approver_department_id,
        c.department_name AS approver_department_name, c.outcome,
        (SELECT max(r.event_timestamp) FROM gold.process_event_log r
          WHERE r.case_id = c.case_id AND r.activity = 'Approval requested'
            AND coalesce(r.approval_level, 0) = coalesce(c.approval_level, 0)
            AND r.event_timestamp <= c.event_timestamp)                       AS requested_at
    FROM c
)
SELECT
    p.*,
    round(date_diff('second', p.requested_at, p.completed_at) / 3600.0, 3)    AS approval_hours,
    (SELECT count(*) FROM gold.process_event_log x WHERE x.case_id = p.case_id
       AND x.activity = 'Approval reminder sent' AND x.event_timestamp BETWEEN p.requested_at AND p.completed_at)
                                                                              AS reminders_in_between,
    (SELECT count(*) FROM gold.process_event_log x WHERE x.case_id = p.case_id
       AND x.activity IN ('Approval escalated', 'Approval delay reported')
       AND x.event_timestamp BETWEEN p.requested_at AND p.completed_at)       AS escalations_in_between,
    coalesce(date_diff('second', p.requested_at, p.completed_at) / 3600.0 > getvariable('bottleneck_threshold_hours'), FALSE)
                                                                              AS over_threshold
FROM paired p;

-- dataset: gold.process_approval_backlog_monthly
-- description: Approval requests still open at each month end (requested on or before the month end, no completion by then) - an observable approval backlog.
-- grain: one row per month end
CREATE OR REPLACE TABLE gold.process_approval_backlog_monthly AS
WITH req AS (
    SELECT r.case_id, r.event_id, r.event_timestamp AS requested_at,
           (SELECT min(c.event_timestamp) FROM gold.process_event_log c
             WHERE c.case_id = r.case_id AND c.activity = 'Approval completed'
               AND c.event_timestamp >= r.event_timestamp)                    AS completed_at
    FROM gold.process_event_log r WHERE r.activity = 'Approval requested'
),
months AS (
    SELECT CAST(m AS DATE) + INTERVAL 1 MONTH - INTERVAL 1 DAY AS month_end
    FROM range(date_trunc('month', (SELECT min(requested_at) FROM req)),
               date_trunc('month', (SELECT max(requested_at) FROM req)) + INTERVAL 1 MONTH,
               INTERVAL 1 MONTH) AS t(m)
)
SELECT
    CAST(m.month_end AS DATE)                                                 AS month_end,
    count(r.event_id)                                                         AS open_approval_requests,
    count(DISTINCT r.case_id)                                                 AS cases_awaiting_approval,
    round(median(date_diff('second', r.requested_at, CAST(m.month_end AS TIMESTAMP) + INTERVAL 1 DAY) / 3600.0), 2)
                                                                              AS median_open_age_hours
FROM months m
LEFT JOIN req r ON r.requested_at < CAST(m.month_end AS TIMESTAMP) + INTERVAL 1 DAY
               AND (r.completed_at IS NULL OR r.completed_at >= CAST(m.month_end AS TIMESTAMP) + INTERVAL 1 DAY)
GROUP BY m.month_end;

-- dataset: gold.process_exception_delays
-- description: Throughput of cases by exception category compared with cases without any exception (observed elapsed hours, first to last event).
-- grain: one row per exception category (including 'none')
CREATE OR REPLACE TABLE gold.process_exception_delays AS
WITH cats AS (
    SELECT DISTINCT case_id, exception_category
    FROM gold.process_event_log WHERE exception_category IS NOT NULL
),
cases AS (
    SELECT case_id, throughput_hours FROM gold.process_cases
),
by_cat AS (
    SELECT c.exception_category, count(*) AS case_count,
           round(median(k.throughput_hours), 2) AS median_throughput_hours,
           round(quantile_cont(k.throughput_hours, 0.9), 2) AS p90_throughput_hours
    FROM cats c JOIN cases k USING (case_id)
    GROUP BY c.exception_category
    UNION ALL
    SELECT 'none', count(*), round(median(throughput_hours), 2), round(quantile_cont(throughput_hours, 0.9), 2)
    FROM cases WHERE case_id NOT IN (SELECT case_id FROM cats)
)
SELECT
    b.*,
    round(b.median_throughput_hours - (SELECT median_throughput_hours FROM by_cat WHERE exception_category = 'none'), 2)
                                                                              AS median_hours_above_no_exception
FROM by_cat b;
