-- =============================================================================
-- Databricks translation of sql/gold/02_fact_invoice.sql (example for all Gold files).
-- STATUS: migration-ready draft. NOT executed or tested on Databricks.
-- Changes from the DuckDB original (everything else is unchanged ANSI SQL):
--   * USE CATALOG transmutiq (three-level names catalog.schema.table);
--   * date_diff('day', a, b)  ->  datediff(DAY, a, b)   (same argument order: start, end);
--   * the table is a Delta table (Databricks default) - CREATE OR REPLACE keeps history.
-- =============================================================================

USE CATALOG transmutiq;

CREATE OR REPLACE TABLE gold.fact_invoice AS
WITH
snap AS (SELECT snapshot_date FROM silver.company LIMIT 1),
lines AS (
    SELECT invoice_id, count(*) AS line_count, sum(quantity) AS total_quantity
    FROM silver.invoice_line_items GROUP BY invoice_id
),
appr AS (
    SELECT
        invoice_id,
        count(*)                                                        AS approval_steps,
        max(approval_level)                                             AS max_approval_level,
        min(assigned_at)                                                AS approval_first_assigned_at,
        max(decided_at)                                                 AS approval_last_decided_at,
        count(CASE WHEN escalation_status = 'escalated' THEN 1 END) AS approval_escalations,
        count(CASE WHEN escalation_status = 'reminder_sent' THEN 1 END) AS approval_reminders,
        count(CASE WHEN is_pending THEN 1 END)                     AS approvals_pending,
        sum(CASE WHEN NOT is_pending THEN elapsed_hours END)            AS approval_hours_decided
    FROM silver.approvals GROUP BY invoice_id
),
pay AS (
    SELECT
        invoice_id,
        count(*)                                                        AS payment_records,
        sum(CASE WHEN status = 'executed' THEN amount ELSE 0 END)       AS amount_paid,
        sum(CASE WHEN status = 'executed' THEN discount_amount ELSE 0 END) AS discount_taken,
        max(CASE WHEN status = 'executed' THEN payment_date END)        AS executed_payment_date,
        count(CASE WHEN status = 'returned' THEN 1 END)            AS payments_returned
    FROM silver.payments GROUP BY invoice_id
)
SELECT
    i.invoice_id,
    i.invoice_number,
    i.supplier_id,
    s.legal_name                                                        AS supplier_name,
    s.country                                                           AS supplier_country,
    s.category                                                          AS supplier_category,
    i.invoice_date,
    CAST(date_trunc('month', i.invoice_date) AS DATE)                   AS invoice_month,
    i.received_date,
    i.due_date,
    i.posting_date,
    i.payment_date,
    i.currency,
    i.net_amount,
    i.vat_rate,
    i.vat_amount,
    i.gross_amount,
    i.invoice_format,
    i.channel,
    i.language,
    i.cost_center,
    i.processing_status,
    i.approval_status,
    i.payment_status,
    i.hold_reason,
    coalesce(l.line_count, 0)                                           AS line_count,
    i.po_reference,
    v.matched_po_id,
    v.po_type,
    po.department_id                                                    AS po_department_id,
    v.po_net_amount,
    v.matched_gr_id,
    gr.receipt_date                                                     AS goods_receipt_date,
    coalesce(a.approval_steps, 0)                                       AS approval_steps,
    a.max_approval_level,
    a.approval_first_assigned_at,
    a.approval_last_decided_at,
    a.approval_hours_decided,
    coalesce(a.approval_escalations, 0)                                 AS approval_escalations,
    coalesce(a.approval_reminders, 0)                                   AS approval_reminders,
    coalesce(a.approvals_pending, 0)                                    AS approvals_pending,
    coalesce(p.payment_records, 0)                                      AS payment_records,
    coalesce(p.amount_paid, 0)                                          AS amount_paid,
    coalesce(p.discount_taken, 0)                                       AS discount_taken,
    coalesce(p.payments_returned, 0)                                    AS payments_returned,
    datediff(DAY, i.received_date, i.payment_date)                   AS days_receipt_to_payment,
    datediff(DAY, i.due_date, i.payment_date)                        AS days_paid_after_due,
    i.payment_status = 'paid'                                           AS is_paid,
    i.processing_status = 'rejected' OR i.payment_status = 'not_payable' AS is_rejected,
    -- Open = still to be paid at the snapshot (not paid, not rejected / not payable).
    i.payment_status NOT IN ('paid', 'not_payable') AND i.processing_status <> 'rejected'
                                                                        AS is_open,
    i.payment_status NOT IN ('paid', 'not_payable') AND i.processing_status <> 'rejected'
        AND i.due_date < snap.snapshot_date                             AS is_open_overdue,
    coalesce(i.payment_date > i.due_date, FALSE)                        AS is_paid_late,
    v.flag_overdue                                                      AS is_overdue,
    v.days_overdue,
    CASE WHEN i.payment_status NOT IN ('paid', 'not_payable') AND i.processing_status <> 'rejected'
         THEN i.gross_amount ELSE CAST(0 AS DECIMAL(18, 2)) END         AS outstanding_amount,
    v.exception_flag_count,
    v.exception_flag_count > 0                                          AS has_exception,
    v.duplicate_of_invoice_id,
    v.flag_duplicate_candidate,
    v.flag_vat_rate_unexpected,
    v.flag_vat_amount_mismatch,
    v.flag_line_total_mismatch,
    v.flag_iban_invalid,
    v.flag_supplier_name_mismatch OR v.flag_vat_id_mismatch OR v.flag_iban_mismatch_master
                                                                        AS flag_supplier_data_mismatch,
    v.flag_po_reference_missing,
    v.flag_po_not_found OR v.flag_po_supplier_mismatch                  AS flag_po_reference_invalid,
    v.flag_price_variance,
    v.flag_goods_receipt_missing,
    v.flag_quantity_exceeds_accepted,
    v.flag_approval_sla_breached
FROM silver.invoices i
CROSS JOIN snap
JOIN silver.invoice_validation v      ON v.invoice_id = i.invoice_id
LEFT JOIN silver.suppliers s          ON s.supplier_id = i.supplier_id
LEFT JOIN silver.purchase_orders po   ON po.po_id = v.matched_po_id
LEFT JOIN silver.goods_receipts gr    ON gr.gr_id = v.matched_gr_id
LEFT JOIN lines l                     ON l.invoice_id = i.invoice_id
LEFT JOIN appr a                      ON a.invoice_id = i.invoice_id
LEFT JOIN pay p                       ON p.invoice_id = i.invoice_id;
