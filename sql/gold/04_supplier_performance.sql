-- =============================================================================
-- Gold: supplier performance. Monetary values stay in their currency: the grain
-- includes currency, so a supplier invoicing in two currencies gets two rows.
-- =============================================================================

-- dataset: gold.supplier_performance
-- description: Invoice volume, value, payment behaviour, overdue and exception frequency per supplier and currency.
-- grain: one row per supplier and invoice currency
CREATE OR REPLACE TABLE gold.supplier_performance AS
SELECT
    f.supplier_id,
    any_value(f.supplier_name)                                              AS supplier_name,
    any_value(f.supplier_country)                                           AS supplier_country,
    any_value(f.supplier_category)                                          AS supplier_category,
    any_value(ds.supplier_status)                                           AS supplier_status,
    f.currency,
    count(*)                                                                AS invoice_count,
    sum(f.gross_amount)                                                     AS total_gross_amount,
    sum(f.net_amount)                                                       AS total_net_amount,
    round(avg(f.gross_amount), 2)                                           AS avg_gross_amount,
    min(f.invoice_date)                                                     AS first_invoice_date,
    max(f.invoice_date)                                                     AS last_invoice_date,
    count(DISTINCT f.invoice_month)                                         AS active_months,
    count(CASE WHEN f.is_paid THEN 1 END)                              AS paid_invoice_count,
    round(avg(f.days_receipt_to_payment), 2)                                AS avg_days_receipt_to_payment,
    round(avg(f.days_paid_after_due), 2)                                    AS avg_days_paid_after_due,
    count(CASE WHEN f.is_paid_late THEN 1 END)                         AS paid_late_count,
    count(CASE WHEN f.is_overdue THEN 1 END)                           AS overdue_invoice_count,
    count(CASE WHEN f.is_open_overdue THEN 1 END)                      AS open_overdue_count,
    count(CASE WHEN f.is_open THEN 1 END)                              AS open_invoice_count,
    sum(f.outstanding_amount)                                               AS outstanding_amount,
    count(CASE WHEN f.has_exception THEN 1 END)                        AS exception_invoice_count,
    round(count(CASE WHEN f.has_exception THEN 1 END) * 1.0 / count(*), 4)
                                                                            AS exception_rate,
    CAST(sum(f.exception_flag_count) AS BIGINT)                                             AS exception_flags_total,
    count(CASE WHEN f.flag_duplicate_candidate THEN 1 END)             AS duplicate_candidate_count
FROM gold.fact_invoice f
LEFT JOIN gold.dim_supplier ds ON ds.supplier_id = f.supplier_id
GROUP BY f.supplier_id, f.currency;

-- dataset: gold.supplier_monthly_activity
-- description: Monthly invoice activity per supplier and currency.
-- grain: one row per supplier, invoice month and currency
CREATE OR REPLACE TABLE gold.supplier_monthly_activity AS
SELECT
    supplier_id,
    invoice_month,
    currency,
    count(*)                                                 AS invoice_count,
    sum(gross_amount)                                        AS total_gross_amount,
    count(CASE WHEN is_paid THEN 1 END)                 AS paid_invoice_count,
    count(CASE WHEN is_overdue THEN 1 END)              AS overdue_invoice_count,
    count(CASE WHEN has_exception THEN 1 END)           AS exception_invoice_count
FROM gold.fact_invoice
GROUP BY supplier_id, invoice_month, currency;
