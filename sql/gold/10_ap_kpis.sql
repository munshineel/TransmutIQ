-- =============================================================================
-- Gold: consolidated AP operational KPIs, one row per KPI (and dimension value).
-- Monetary KPIs carry a currency and are never summed across currencies.
-- Every row states its definition. Status-dependent KPIs are as of the snapshot.
-- =============================================================================

-- dataset: gold.ap_kpis
-- description: Consolidated AP KPIs (volumes, values, paid/outstanding/overdue, approval and processing durations, exceptions, status and monthly volumes) with definitions.
-- grain: one row per KPI, dimension value and currency
CREATE OR REPLACE TABLE gold.ap_kpis AS
WITH f AS (SELECT * FROM gold.fact_invoice),
snap AS (SELECT snapshot_date FROM silver.company LIMIT 1)
SELECT k.*, (SELECT snapshot_date FROM snap) AS as_of_date FROM (
    SELECT 'total_invoices' AS kpi_id, 'volume' AS kpi_group, 'Total invoices' AS kpi_name,
           CAST(NULL AS VARCHAR) AS dimension, CAST(NULL AS VARCHAR) AS dimension_value, CAST(NULL AS VARCHAR) AS currency,
           CAST(count(*) AS DOUBLE) AS value, 'invoices' AS unit,
           'COUNT of invoices in gold.fact_invoice' AS definition FROM f
    UNION ALL
    SELECT 'total_invoice_value', 'value', 'Total invoice value (gross)', NULL, NULL, currency,
           CAST(sum(gross_amount) AS DOUBLE), currency, 'SUM(gross_amount) per currency' FROM f GROUP BY currency
    UNION ALL
    SELECT 'average_invoice_value', 'value', 'Average invoice value (gross)', NULL, NULL, currency,
           round(avg(gross_amount), 2), currency, 'AVG(gross_amount) per currency' FROM f GROUP BY currency
    UNION ALL
    SELECT 'paid_invoices', 'payment', 'Paid invoices', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_paid THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices with payment_status = paid' FROM f
    UNION ALL
    SELECT 'paid_invoice_value', 'payment', 'Paid invoice value (gross)', NULL, NULL, currency,
           CAST(sum(CASE WHEN is_paid THEN gross_amount ELSE 0 END) AS DOUBLE), currency,
           'SUM(gross_amount) of paid invoices per currency' FROM f GROUP BY currency
    UNION ALL
    SELECT 'outstanding_invoices', 'payment', 'Outstanding invoices', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_open THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices not paid and not rejected / not payable at the snapshot' FROM f
    UNION ALL
    SELECT 'outstanding_invoice_value', 'payment', 'Outstanding invoice value (gross)', NULL, NULL, currency,
           CAST(sum(outstanding_amount) AS DOUBLE), currency,
           'SUM(gross_amount) of outstanding invoices per currency' FROM f GROUP BY currency
    UNION ALL
    SELECT 'overdue_invoices', 'payment', 'Overdue open invoices', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_open_overdue THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of outstanding invoices with due_date < snapshot date' FROM f
    UNION ALL
    SELECT 'overdue_invoice_value', 'payment', 'Overdue open invoice value (gross)', NULL, NULL, currency,
           CAST(sum(CASE WHEN is_open_overdue THEN gross_amount ELSE 0 END) AS DOUBLE), currency,
           'SUM(gross_amount) of overdue open invoices per currency' FROM f GROUP BY currency
    UNION ALL
    SELECT 'invoices_paid_late', 'payment', 'Invoices paid after due date', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_paid_late THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices with payment_date > due_date' FROM f
    UNION ALL
    SELECT 'overdue_invoices_total', 'payment', 'Overdue invoices (paid late or open overdue)', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_overdue THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices paid after due date or unpaid and past due at the snapshot (Silver flag_overdue)' FROM f
    UNION ALL
    SELECT 'on_time_payment_rate', 'payment', 'On-time payment rate', NULL, NULL, NULL,
           round(count(CASE WHEN is_paid AND NOT is_paid_late THEN 1 END) * 1.0
                 / nullif(count(CASE WHEN is_paid THEN 1 END), 0), 4), 'ratio',
           'Paid invoices with payment_date <= due_date / paid invoices' FROM f
    UNION ALL
    SELECT 'average_approval_duration', 'approval', 'Average approval step duration', NULL, NULL, NULL,
           round(avg(duration_hours), 2), 'hours',
           'AVG(decided_at - assigned_at) over decided approval steps, in hours' FROM gold.approval_performance
    UNION ALL
    SELECT 'median_approval_duration', 'approval', 'Median approval step duration', NULL, NULL, NULL,
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_hours), 2), 'hours',
           'MEDIAN(decided_at - assigned_at) over decided approval steps, in hours' FROM gold.approval_performance
    UNION ALL
    SELECT 'pending_approvals', 'approval', 'Pending approval steps', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_pending THEN 1 END) AS DOUBLE), 'approval steps',
           'COUNT of approval steps without a decision at the snapshot' FROM gold.approval_performance
    UNION ALL
    SELECT 'delayed_approvals', 'approval', 'Delayed approval steps', NULL, NULL, NULL,
           CAST(count(CASE WHEN is_delayed THEN 1 END) AS DOUBLE), 'approval steps',
           'COUNT of approval steps open longer than the approval SLA' FROM gold.approval_performance
    UNION ALL
    SELECT 'average_processing_duration', 'processing', 'Average observed processing duration', NULL, NULL, NULL,
           round(avg(receipt_to_payment_hours), 2), 'hours',
           'AVG hours from first Invoice received to first Payment completed event (completed cases only)'
    FROM gold.invoice_processing_times
    UNION ALL
    SELECT 'median_processing_duration', 'processing', 'Median observed processing duration', NULL, NULL, NULL,
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY receipt_to_payment_hours), 2), 'hours',
           'MEDIAN hours from first Invoice received to first Payment completed event (completed cases only)'
    FROM gold.invoice_processing_times
    UNION ALL
    SELECT 'exception_invoices', 'exceptions', 'Invoices with at least one exception flag', NULL, NULL, NULL,
           CAST(count(CASE WHEN has_exception THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices with exception_flag_count > 0 (Silver business-anomaly flags)' FROM f
    UNION ALL
    SELECT 'exception_rate', 'exceptions', 'Exception rate', NULL, NULL, NULL,
           round(avg(CASE WHEN has_exception THEN 1.0 ELSE 0.0 END), 4), 'ratio',
           'Invoices with exception_flag_count > 0 / all invoices' FROM f
    UNION ALL
    SELECT 'exception_count_by_type', 'exceptions', 'Invoices per exception type', 'exception_type',
           exception_type, NULL, CAST(count(DISTINCT invoice_id) AS DOUBLE), 'invoices',
           'COUNT DISTINCT invoices per Silver validation exception type (gold.invoice_exceptions)'
    FROM gold.invoice_exceptions WHERE exception_source = 'silver_validation' GROUP BY exception_type
    UNION ALL
    SELECT 'duplicate_candidates', 'exceptions', 'Duplicate invoice candidates', NULL, NULL, NULL,
           CAST(count(CASE WHEN flag_duplicate_candidate THEN 1 END) AS DOUBLE), 'invoices',
           'COUNT of invoices flagged as duplicate candidates of an earlier invoice' FROM f
    UNION ALL
    SELECT 'invoices_by_processing_status', 'status', 'Invoices by processing status', 'processing_status',
           processing_status, NULL, CAST(count(*) AS DOUBLE), 'invoices',
           'COUNT of invoices per processing_status at the snapshot' FROM f GROUP BY processing_status
    UNION ALL
    SELECT 'invoices_by_payment_status', 'status', 'Invoices by payment status', 'payment_status',
           payment_status, NULL, CAST(count(*) AS DOUBLE), 'invoices',
           'COUNT of invoices per payment_status at the snapshot' FROM f GROUP BY payment_status
    UNION ALL
    SELECT 'monthly_invoice_volume', 'volume', 'Invoices per month', 'invoice_month',
           strftime(invoice_month, '%Y-%m'), NULL, CAST(count(*) AS DOUBLE), 'invoices',
           'COUNT of invoices per calendar month of invoice_date' FROM f GROUP BY invoice_month
) k;
