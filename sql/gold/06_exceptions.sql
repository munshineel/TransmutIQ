-- =============================================================================
-- Gold: observable operational exceptions. Sources (operational data only):
--   silver_validation : the business-anomaly flags of silver.invoice_validation
--   process_event     : exception categories recorded on 'Exception detected' events
--   invoice_hold      : hold reason of invoices on hold at the snapshot
-- Ground-truth labels are NOT used.
-- =============================================================================

-- dataset: gold.invoice_exceptions
-- description: Long list of observed exceptions per invoice, with source and invoice context.
-- grain: one row per invoice, exception source and exception type
CREATE OR REPLACE TABLE gold.invoice_exceptions AS
WITH flags AS (
    SELECT invoice_id, replace(flag_name, 'flag_', '') AS exception_type
    FROM (
        SELECT invoice_id,
               flag_supplier_unknown, flag_supplier_not_active, flag_supplier_master_incomplete,
               flag_supplier_name_mismatch, flag_vat_id_mismatch, flag_vat_id_missing, flag_vat_id_format_invalid,
               flag_iban_invalid, flag_iban_mismatch_master, flag_vat_rate_unexpected, flag_vat_amount_mismatch,
               flag_gross_amount_mismatch, flag_line_total_mismatch, flag_line_arithmetic_error,
               flag_currency_differs_from_supplier, flag_currency_differs_from_po, flag_po_reference_missing,
               flag_po_not_found, flag_po_supplier_mismatch, flag_price_variance, flag_line_without_po_line,
               flag_po_overbilled, flag_goods_receipt_missing, flag_quantity_exceeds_accepted,
               flag_duplicate_candidate, flag_due_before_invoice_date, flag_overdue, flag_approval_sla_breached,
               flag_approval_status_inconsistent, flag_payment_status_inconsistent, flag_payment_amount_mismatch,
               flag_duplicate_payment_reference, flag_payment_returned
        FROM silver.invoice_validation
    ) UNPIVOT (flag_value FOR flag_name IN (
               flag_supplier_unknown, flag_supplier_not_active, flag_supplier_master_incomplete,
               flag_supplier_name_mismatch, flag_vat_id_mismatch, flag_vat_id_missing, flag_vat_id_format_invalid,
               flag_iban_invalid, flag_iban_mismatch_master, flag_vat_rate_unexpected, flag_vat_amount_mismatch,
               flag_gross_amount_mismatch, flag_line_total_mismatch, flag_line_arithmetic_error,
               flag_currency_differs_from_supplier, flag_currency_differs_from_po, flag_po_reference_missing,
               flag_po_not_found, flag_po_supplier_mismatch, flag_price_variance, flag_line_without_po_line,
               flag_po_overbilled, flag_goods_receipt_missing, flag_quantity_exceeds_accepted,
               flag_duplicate_candidate, flag_due_before_invoice_date, flag_overdue, flag_approval_sla_breached,
               flag_approval_status_inconsistent, flag_payment_status_inconsistent, flag_payment_amount_mismatch,
               flag_duplicate_payment_reference, flag_payment_returned))
    WHERE flag_value
),
observed AS (
    SELECT invoice_id, 'silver_validation' AS exception_source, exception_type FROM flags
    UNION
    SELECT invoice_id, 'process_event', exception_category
    FROM silver.process_events WHERE activity = 'Exception detected' AND exception_category IS NOT NULL
    UNION
    SELECT invoice_id, 'invoice_hold', hold_reason FROM silver.invoices WHERE hold_reason IS NOT NULL
)
SELECT
    o.invoice_id,
    o.exception_source,
    o.exception_type,
    f.supplier_id,
    f.invoice_month,
    f.currency,
    f.gross_amount,
    f.processing_status,
    f.payment_status
FROM observed o
JOIN gold.fact_invoice f ON f.invoice_id = o.invoice_id;

-- dataset: gold.exception_summary
-- description: Number of invoices, suppliers and invoice value affected by each observed exception type, per currency.
-- grain: one row per exception source, exception type and currency
CREATE OR REPLACE TABLE gold.exception_summary AS
SELECT
    exception_source,
    exception_type,
    currency,
    count(DISTINCT invoice_id)                                       AS invoice_count,
    count(DISTINCT supplier_id)                                      AS supplier_count,
    sum(gross_amount)                                                AS affected_gross_amount,
    round(count(DISTINCT invoice_id) * 1.0
          / (SELECT count(*) FROM gold.fact_invoice f WHERE f.currency = e.currency), 4)
                                                                     AS share_of_currency_invoices,
    min(invoice_month)                                               AS first_month,
    max(invoice_month)                                               AS last_month
FROM gold.invoice_exceptions e
GROUP BY exception_source, exception_type, currency;

-- dataset: gold.exception_monthly
-- description: Monthly count of invoices with each observed exception type.
-- grain: one row per invoice month, exception source and exception type
CREATE OR REPLACE TABLE gold.exception_monthly AS
SELECT
    invoice_month,
    exception_source,
    exception_type,
    count(DISTINCT invoice_id)                                       AS invoice_count
FROM gold.invoice_exceptions
GROUP BY invoice_month, exception_source, exception_type;
