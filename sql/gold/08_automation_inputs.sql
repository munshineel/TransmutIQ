-- =============================================================================
-- Gold: input metrics for the Stage 4 automation-opportunity scoring.
-- Measured facts only (volumes, manual share, waits, rework, exceptions,
-- approval delays, supplier workload). No scores, savings or ROI are computed here.
-- =============================================================================

-- dataset: gold.automation_activity_inputs
-- description: Per-activity volume, manual share, waiting time, rework and exception indicators as Stage 4 scoring inputs.
-- grain: one row per activity
CREATE OR REPLACE TABLE gold.automation_activity_inputs AS
WITH period AS (
    SELECT count(DISTINCT CAST(date_trunc('month', event_timestamp) AS DATE)) AS months_observed
    FROM silver.process_events
)
SELECT
    p.activity,
    count(*)                                                                  AS event_count,
    count(DISTINCT p.invoice_id)                                              AS invoice_count,
    round(count(*) * 1.0 / any_value(period.months_observed), 2)              AS avg_events_per_month,
    any_value(period.months_observed)                                         AS months_observed,
    count(CASE WHEN p.is_manual THEN 1 END)                              AS manual_event_count,
    round(count(CASE WHEN p.is_manual THEN 1 END) * 1.0 / count(*), 4)   AS manual_share,
    round(count(CASE WHEN p.is_system THEN 1 END) * 1.0 / count(*), 4)   AS system_share,
    round(avg(p.hours_since_previous_event), 2)                               AS avg_wait_hours_before,
    round(percentile_cont(0.5) WITHIN GROUP (ORDER BY p.hours_since_previous_event), 2)
                                                                              AS median_wait_hours_before,
    count(CASE WHEN p.is_repeat_activity THEN 1 END)                     AS repeat_event_count,
    round(count(CASE WHEN p.is_repeat_activity THEN 1 END) * 1.0 / count(*), 4)
                                                                              AS repeat_share,
    count(CASE WHEN p.outcome IN ('failed', 'on_hold', 'rejected') OR p.exception_category IS NOT NULL
               THEN 1 END)                                                    AS exception_event_count,
    round(count(CASE WHEN p.outcome IN ('failed', 'on_hold', 'rejected') OR p.exception_category IS NOT NULL
                     THEN 1 END) * 1.0 / count(*), 4)                         AS exception_event_share
FROM silver.process_events p
CROSS JOIN period
GROUP BY p.activity;

-- dataset: gold.supplier_workload
-- description: AP workload generated per supplier: invoices, exception invoices, e-mails, support tickets and supplier-contact events.
-- grain: one row per supplier
CREATE OR REPLACE TABLE gold.supplier_workload AS
WITH inv AS (
    SELECT supplier_id, count(*) AS invoice_count,
           count(CASE WHEN has_exception THEN 1 END) AS exception_invoice_count,
           CAST(sum(exception_flag_count) AS BIGINT) AS exception_flags_total
    FROM gold.fact_invoice GROUP BY supplier_id
),
mail AS (
    SELECT related_supplier_id AS supplier_id, count(*) AS email_count,
           count(CASE WHEN direction = 'inbound' THEN 1 END) AS inbound_email_count
    FROM silver.emails WHERE related_supplier_id IS NOT NULL GROUP BY related_supplier_id
),
tix AS (
    SELECT related_supplier_id AS supplier_id, count(*) AS support_ticket_count
    FROM silver.support_tickets WHERE related_supplier_id IS NOT NULL GROUP BY related_supplier_id
),
ev AS (
    SELECT supplier_id,
           count(CASE WHEN activity = 'Supplier contacted' THEN 1 END)     AS supplier_contacted_events,
           count(CASE WHEN activity = 'Invoice corrected' THEN 1 END)      AS invoice_corrected_events,
           count(CASE WHEN is_manual THEN 1 END)                           AS manual_event_count
    FROM silver.process_events GROUP BY supplier_id
)
SELECT
    s.supplier_id,
    s.supplier_name,
    s.supplier_country,
    s.supplier_category,
    coalesce(inv.invoice_count, 0)                     AS invoice_count,
    coalesce(inv.exception_invoice_count, 0)           AS exception_invoice_count,
    coalesce(inv.exception_flags_total, 0)             AS exception_flags_total,
    coalesce(mail.email_count, 0)                      AS email_count,
    coalesce(mail.inbound_email_count, 0)              AS inbound_email_count,
    coalesce(tix.support_ticket_count, 0)              AS support_ticket_count,
    coalesce(ev.supplier_contacted_events, 0)          AS supplier_contacted_events,
    coalesce(ev.invoice_corrected_events, 0)           AS invoice_corrected_events,
    coalesce(ev.manual_event_count, 0)                 AS manual_event_count
FROM gold.dim_supplier s
LEFT JOIN inv  ON inv.supplier_id = s.supplier_id
LEFT JOIN mail ON mail.supplier_id = s.supplier_id
LEFT JOIN tix  ON tix.supplier_id = s.supplier_id
LEFT JOIN ev   ON ev.supplier_id = s.supplier_id;

-- dataset: gold.automation_process_inputs
-- description: Process-level input metrics for Stage 4 (volumes, manual share, durations, rework, exceptions, approval delays, supplier contact).
-- grain: one row per metric
CREATE OR REPLACE TABLE gold.automation_process_inputs AS
WITH f AS (SELECT * FROM gold.fact_invoice),
months AS (SELECT count(DISTINCT invoice_month) AS n FROM gold.fact_invoice),
t AS (SELECT * FROM gold.invoice_processing_times),
a AS (SELECT * FROM gold.approval_performance),
e AS (SELECT * FROM silver.process_events)
SELECT * FROM (
    SELECT 'volume' AS metric_group, 'invoices_total' AS metric, CAST(count(*) AS DOUBLE) AS value, 'invoices' AS unit,
           'Number of invoices in the data period' AS definition FROM f
    UNION ALL SELECT 'volume', 'invoices_per_month_avg', round(count(*) * 1.0 / any_value(months.n), 2), 'invoices/month',
           'Invoices divided by the number of invoice months' FROM f CROSS JOIN months
    UNION ALL SELECT 'volume', 'invoice_lines_total', CAST((SELECT count(*) FROM silver.invoice_line_items) AS DOUBLE), 'lines',
           'Number of invoice line items' FROM months
    UNION ALL SELECT 'volume', 'process_events_total', CAST(count(*) AS DOUBLE), 'events',
           'Number of recorded process events' FROM e
    UNION ALL SELECT 'manual_work', 'manual_event_share', round(avg(CASE WHEN is_manual THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Events performed by a named employee / all events' FROM e
    UNION ALL SELECT 'manual_work', 'manual_events_per_invoice', round(count(CASE WHEN is_manual THEN 1 END) * 1.0 / count(DISTINCT invoice_id), 3), 'events/invoice',
           'Manual events divided by invoices with events' FROM e
    UNION ALL SELECT 'manual_work', 'non_structured_invoice_share', round(avg(CASE WHEN invoice_format IN ('pdf', 'scanned_pdf') THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Invoices received as ordinary or scanned PDF (no structured e-invoice data) / all invoices' FROM f
    UNION ALL SELECT 'duration', 'median_receipt_to_payment_hours', round(percentile_cont(0.5) WITHIN GROUP (ORDER BY receipt_to_payment_hours), 2), 'hours',
           'Median hours from first Invoice received to first Payment completed (completed cases)' FROM t
    UNION ALL SELECT 'duration', 'median_receipt_to_registration_hours', round(percentile_cont(0.5) WITHIN GROUP (ORDER BY receipt_to_registration_hours), 2), 'hours',
           'Median hours from Invoice received to Invoice registered' FROM t
    UNION ALL SELECT 'duration', 'median_registration_to_validation_hours', round(percentile_cont(0.5) WITHIN GROUP (ORDER BY registration_to_validation_hours), 2), 'hours',
           'Median hours from Invoice registered to the final Invoice validated' FROM t
    UNION ALL SELECT 'rework', 'rework_invoice_share', round(avg(CASE WHEN has_rework THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Invoices validated more than once / all invoices' FROM t
    UNION ALL SELECT 'exceptions', 'exception_invoice_share', round(avg(CASE WHEN has_exception THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Invoices with at least one Silver business-anomaly flag / all invoices' FROM f
    UNION ALL SELECT 'exceptions', 'exception_event_invoice_share', round(count(DISTINCT CASE WHEN activity = 'Exception detected' THEN invoice_id END) * 1.0 / (SELECT count(*) FROM silver.invoices), 4), 'ratio',
           'Invoices with an Exception detected event / all invoices' FROM e
    UNION ALL SELECT 'approvals', 'approval_required_share', round(avg(CASE WHEN approval_steps > 0 THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Invoices with at least one approval step / all invoices' FROM f
    UNION ALL SELECT 'approvals', 'avg_approval_step_hours', round(avg(duration_hours), 2), 'hours',
           'Average hours from assignment to decision of decided approval steps' FROM a
    UNION ALL SELECT 'approvals', 'delayed_approval_step_share', round(avg(CASE WHEN is_delayed THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Approval steps exceeding the SLA / all approval steps' FROM a
    UNION ALL SELECT 'supplier_contact', 'supplier_emails_per_month_avg', round((SELECT count(*) FROM silver.emails WHERE direction = 'inbound') * 1.0 / any_value(months.n), 2), 'emails/month',
           'Inbound e-mails divided by the number of invoice months' FROM months
    UNION ALL SELECT 'supplier_contact', 'support_tickets_per_month_avg', round((SELECT count(*) FROM silver.support_tickets) * 1.0 / any_value(months.n), 2), 'tickets/month',
           'Support tickets divided by the number of invoice months' FROM months
) x;
