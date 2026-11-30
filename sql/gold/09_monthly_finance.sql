-- =============================================================================
-- Gold: monthly finance performance. Grain includes currency: amounts in
-- different currencies are never added together.
-- Month = calendar month of the invoice date. Paid / outstanding / overdue
-- status is as of the data snapshot (silver.company.snapshot_date).
-- =============================================================================

-- dataset: gold.monthly_finance
-- description: Invoice count and value, paid, outstanding and overdue value, payment timeliness per invoice month and currency.
-- grain: one row per invoice month and currency
CREATE OR REPLACE TABLE gold.monthly_finance AS
SELECT
    invoice_month,
    currency,
    count(*)                                                                    AS invoice_count,
    sum(net_amount)                                                             AS net_amount,
    sum(vat_amount)                                                             AS vat_amount,
    sum(gross_amount)                                                           AS gross_amount,
    round(avg(gross_amount), 2)                                                 AS avg_gross_amount,
    count(CASE WHEN is_paid THEN 1 END)                                    AS paid_invoice_count,
    sum(CASE WHEN is_paid THEN gross_amount ELSE 0 END)                         AS paid_gross_amount,
    sum(amount_paid)                                                            AS amount_paid,
    sum(discount_taken)                                                         AS discount_taken,
    count(CASE WHEN is_open THEN 1 END)                                    AS outstanding_invoice_count,
    sum(outstanding_amount)                                                     AS outstanding_gross_amount,
    count(CASE WHEN is_open_overdue THEN 1 END)                            AS overdue_open_invoice_count,
    sum(CASE WHEN is_open_overdue THEN gross_amount ELSE 0 END)                 AS overdue_open_gross_amount,
    count(CASE WHEN is_rejected THEN 1 END)                                AS rejected_invoice_count,
    sum(CASE WHEN is_rejected THEN gross_amount ELSE 0 END)                     AS rejected_gross_amount,
    count(CASE WHEN is_paid AND NOT is_paid_late THEN 1 END)               AS paid_on_time_count,
    count(CASE WHEN is_paid_late THEN 1 END)                               AS paid_late_count,
    round(count(CASE WHEN is_paid AND NOT is_paid_late THEN 1 END) * 1.0
          / nullif(count(CASE WHEN is_paid THEN 1 END), 0), 4)             AS on_time_payment_rate,
    round(avg(CASE WHEN is_paid THEN days_receipt_to_payment END), 2)           AS avg_days_receipt_to_payment,
    count(CASE WHEN has_exception THEN 1 END)                              AS exception_invoice_count
FROM gold.fact_invoice
GROUP BY invoice_month, currency;

-- dataset: gold.monthly_payments
-- description: Executed (simulated) payments by payment month and currency: cash-out view.
-- grain: one row per payment month and currency
CREATE OR REPLACE TABLE gold.monthly_payments AS
SELECT
    CAST(date_trunc('month', payment_date) AS DATE)                             AS payment_month,
    currency,
    count(*)                                                                    AS payment_count,
    sum(amount)                                                                 AS amount_paid,
    sum(discount_amount)                                                        AS discount_taken,
    count(DISTINCT payment_run_id)                                              AS payment_runs
FROM silver.payments
WHERE status = 'executed'
GROUP BY CAST(date_trunc('month', payment_date) AS DATE), currency;
