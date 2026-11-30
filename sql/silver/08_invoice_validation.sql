-- =============================================================================
-- Silver: invoice_validation — cross-table financial, supplier, procurement,
-- duplicate, approval and payment checks for every invoice.
--
-- Grain: exactly one row per invoice (silver.invoices.invoice_id).
-- Every flag_* column is a business-anomaly indicator computed from operational
-- data only. Nothing here corrects a value; flags only describe what is observed.
-- Parameters: getvariable('price_tolerance') (relative, e.g. 0.02 = 2 %).
-- =============================================================================

CREATE OR REPLACE TABLE silver.invoice_validation AS
WITH
snap AS (SELECT snapshot_date FROM silver.company LIMIT 1),

base AS (
    SELECT
        i.invoice_id, i.invoice_number, i.invoice_number_normalized, i.supplier_id, i.invoice_date,
        i.received_date, i.due_date, i.currency, i.net_amount, i.vat_amount, i.gross_amount, i.vat_rate,
        i.po_reference, i.delivery_note_reference, i.supplier_name_on_invoice, i.supplier_vat_id_on_invoice,
        i.supplier_iban_on_invoice, i.processing_status, i.approval_status, i.payment_status, i.payment_date,
        i.dq_vat_amount_mismatch, i.dq_gross_amount_mismatch, i.dq_missing_po_reference, i.dq_iban_invalid,
        i.dq_vat_id_format_invalid, i.dq_missing_vat_id, i.dq_due_before_invoice_date,
        s.supplier_id IS NOT NULL                                AS supplier_exists,
        s.status                                                 AS supplier_status,
        s.country                                                AS supplier_country,
        s.category                                               AS supplier_category,
        s.currency                                               AS supplier_currency,
        m.legal_name                                             AS master_legal_name,
        m.vat_id                                                 AS master_vat_id,
        m.iban                                                   AS master_iban,
        m.dq_master_data_incomplete                              AS master_data_incomplete,
        silver.expected_vat_rate(s.country, s.category)          AS expected_vat_rate
    FROM silver.invoices i
    LEFT JOIN silver.suppliers s               ON s.supplier_id = i.supplier_id
    LEFT JOIN silver.supplier_master_records m ON m.supplier_id = i.supplier_id
),

-- PO referenced by number (soft reference: it may be missing, wrong or another supplier's).
po AS (
    SELECT b.invoice_id, p.po_id, p.supplier_id AS po_supplier_id, p.po_type, p.currency AS po_currency,
           p.net_amount AS po_net_amount, p.status AS po_status
    FROM base b JOIN silver.purchase_orders p ON p.po_number = b.po_reference
    -- po_number is unique (technical check); QUALIFY guarantees the grain regardless.
    QUALIFY row_number() OVER (PARTITION BY b.invoice_id ORDER BY p.po_id) = 1
),

-- Running net amount invoiced against each PO, in order of receipt (this invoice included).
po_billing AS (
    SELECT invoice_id,
           sum(net_amount) OVER (PARTITION BY po_reference ORDER BY received_date, invoice_id
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS po_invoiced_net_to_date,
           row_number() OVER (PARTITION BY po_reference ORDER BY received_date, invoice_id) AS po_invoice_sequence
    FROM silver.invoices WHERE po_reference IS NOT NULL
),

-- Goods receipt for the delivery the invoice bills (same PO and delivery note).
gr AS (
    SELECT po.invoice_id, min(g.gr_id) AS gr_id
    FROM po
    JOIN base b ON b.invoice_id = po.invoice_id
    JOIN silver.goods_receipts g ON g.po_id = po.po_id AND g.delivery_note_number = b.delivery_note_reference
    GROUP BY po.invoice_id
),

line_checks AS (
    SELECT
        l.invoice_id,
        count(*)                                                             AS line_count,
        sum(l.net_amount)                                                    AS lines_net_total,
        bool_or(l.dq_net_amount_mismatch OR l.dq_vat_amount_mismatch OR l.dq_gross_amount_mismatch)
                                                                             AS any_line_arithmetic_error,
        bool_or(l.vat_rate <> b.expected_vat_rate)                           AS any_line_vat_rate_unexpected,
        -- PO matching only when the PO exists and belongs to the invoicing supplier.
        bool_or(po.po_id IS NOT NULL AND po.po_supplier_id = b.supplier_id AND pol.po_line_id IS NULL)
                                                                             AS any_line_without_po_line,
        bool_or(pol.po_line_id IS NOT NULL AND po.po_supplier_id = b.supplier_id
                AND abs(l.unit_price - pol.unit_price) > pol.unit_price * CAST(getvariable('price_tolerance') AS DECIMAL(18, 4)))
                                                                             AS any_price_variance,
        max(CASE WHEN pol.po_line_id IS NOT NULL
                 THEN abs(l.unit_price - pol.unit_price) / nullif(pol.unit_price, 0) END)
                                                                             AS max_price_variance_ratio,
        bool_or(gr.gr_id IS NOT NULL AND l.po_line_number IS NOT NULL
                AND (grl.gr_line_id IS NULL OR l.quantity > grl.accepted_quantity))
                                                                             AS any_quantity_exceeds_accepted,
        bool_or(coalesce(grl.dq_partial_delivery, FALSE))                    AS any_partial_delivery,
        sum(CASE WHEN grl.gr_line_id IS NOT NULL THEN grl.accepted_quantity * pol.unit_price END)
                                                                             AS gr_accepted_value
    FROM silver.invoice_line_items l
    JOIN base b ON b.invoice_id = l.invoice_id
    LEFT JOIN po  ON po.invoice_id = l.invoice_id
    LEFT JOIN silver.purchase_order_line_items pol
           ON pol.po_id = po.po_id AND pol.line_number = l.po_line_number
    LEFT JOIN gr  ON gr.invoice_id = l.invoice_id
    LEFT JOIN silver.goods_receipt_line_items grl
           ON grl.gr_id = gr.gr_id AND grl.po_line_id = pol.po_line_id
    GROUP BY l.invoice_id
),

-- Duplicate candidates: an earlier invoice (by received date, then id) of the same supplier with
-- the same normalised invoice number, or with the same gross amount and invoice date.
dup AS (
    SELECT
        invoice_id,
        CASE WHEN row_number() OVER w_number > 1 THEN first_value(invoice_id) OVER w_number END AS dup_by_number,
        CASE WHEN row_number() OVER w_amount > 1 THEN first_value(invoice_id) OVER w_amount END AS dup_by_amount
    FROM silver.invoices
    WINDOW
        w_number AS (PARTITION BY supplier_id, invoice_number_normalized ORDER BY received_date, invoice_id),
        w_amount AS (PARTITION BY supplier_id, gross_amount, invoice_date ORDER BY received_date, invoice_id)
),

appr AS (
    SELECT invoice_id,
           count(*)                                                    AS approval_steps,
           sum(CASE WHEN outcome = 'approved' THEN 1 ELSE 0 END)       AS approvals_approved,
           sum(CASE WHEN outcome = 'rejected' THEN 1 ELSE 0 END)       AS approvals_rejected,
           sum(CASE WHEN outcome = 'pending' THEN 1 ELSE 0 END)        AS approvals_pending,
           bool_or(dq_sla_breached)                                    AS any_approval_sla_breached
    FROM silver.approvals GROUP BY invoice_id
),

pay AS (
    SELECT invoice_id,
           count(*)                                                    AS payment_records,
           sum(CASE WHEN status = 'executed' THEN 1 ELSE 0 END)        AS payments_executed,
           sum(CASE WHEN status = 'returned' THEN 1 ELSE 0 END)        AS payments_returned,
           bool_or(dq_amount_differs_from_invoice)                     AS any_payment_amount_mismatch,
           bool_or(dq_duplicate_payment_reference)                     AS any_duplicate_payment_reference
    FROM silver.payments GROUP BY invoice_id
),

assembled AS (
    SELECT
        b.invoice_id, b.invoice_number, b.supplier_id, b.currency, b.net_amount, b.vat_amount, b.gross_amount,
        b.vat_rate, b.expected_vat_rate,
        b.supplier_exists, b.supplier_status, b.supplier_country,
        po.po_id                                                     AS matched_po_id,
        po.po_type,
        po.po_net_amount,
        pb.po_invoiced_net_to_date,
        pb.po_invoice_sequence,
        gr.gr_id                                                     AS matched_gr_id,
        lc.line_count,
        lc.lines_net_total,
        lc.max_price_variance_ratio,
        silver.money(lc.gr_accepted_value)                           AS gr_accepted_value,
        coalesce(d.dup_by_number, d.dup_by_amount)                   AS duplicate_of_invoice_id,
        CASE WHEN d.dup_by_number IS NOT NULL THEN 'same_normalized_invoice_number'
             WHEN d.dup_by_amount IS NOT NULL THEN 'same_gross_amount_and_invoice_date' END
                                                                     AS duplicate_match_rule,
        coalesce(a.approval_steps, 0)                                AS approval_steps,
        coalesce(p.payment_records, 0)                               AS payment_records,
        coalesce(p.payments_executed, 0)                             AS payments_executed,
        CASE
            WHEN b.payment_date IS NOT NULL AND b.payment_date > b.due_date THEN date_diff('day', b.due_date, b.payment_date)
            WHEN b.payment_status NOT IN ('paid', 'not_payable') AND b.due_date < snap.snapshot_date
                THEN date_diff('day', b.due_date, snap.snapshot_date)
        END                                                          AS days_overdue,

        -- Supplier checks
        NOT b.supplier_exists                                        AS flag_supplier_unknown,
        coalesce(b.supplier_status <> 'active', FALSE)               AS flag_supplier_not_active,
        coalesce(b.master_data_incomplete, FALSE)                    AS flag_supplier_master_incomplete,
        coalesce(b.supplier_name_on_invoice <> b.master_legal_name, FALSE)
                                                                     AS flag_supplier_name_mismatch,
        coalesce(silver.vat_id_key(b.supplier_vat_id_on_invoice) <> silver.vat_id_key(b.master_vat_id), FALSE)
                                                                     AS flag_vat_id_mismatch,
        b.dq_missing_vat_id                                          AS flag_vat_id_missing,
        b.dq_vat_id_format_invalid                                   AS flag_vat_id_format_invalid,
        b.dq_iban_invalid                                            AS flag_iban_invalid,
        coalesce(silver.iban_is_valid(b.supplier_iban_on_invoice) AND silver.iban_is_valid(b.master_iban)
                 AND b.supplier_iban_on_invoice <> b.master_iban, FALSE)
                                                                     AS flag_iban_mismatch_master,
        -- Financial checks
        coalesce(b.vat_rate <> b.expected_vat_rate OR lc.any_line_vat_rate_unexpected, FALSE)
                                                                     AS flag_vat_rate_unexpected,
        b.dq_vat_amount_mismatch                                     AS flag_vat_amount_mismatch,
        b.dq_gross_amount_mismatch                                   AS flag_gross_amount_mismatch,
        coalesce(b.net_amount <> lc.lines_net_total, lc.line_count IS NULL)
                                                                     AS flag_line_total_mismatch,
        coalesce(lc.any_line_arithmetic_error, FALSE)                AS flag_line_arithmetic_error,
        coalesce(b.currency <> b.supplier_currency, FALSE)           AS flag_currency_differs_from_supplier,
        coalesce(b.currency <> po.po_currency, FALSE)                AS flag_currency_differs_from_po,
        -- Procurement checks
        b.dq_missing_po_reference                                    AS flag_po_reference_missing,
        (b.po_reference IS NOT NULL AND po.po_id IS NULL)            AS flag_po_not_found,
        coalesce(po.po_supplier_id <> b.supplier_id, FALSE)          AS flag_po_supplier_mismatch,
        coalesce(lc.any_price_variance, FALSE)                       AS flag_price_variance,
        coalesce(lc.any_line_without_po_line, FALSE)                 AS flag_line_without_po_line,
        -- This invoice pushes the running invoiced net amount above the PO net amount + tolerance.
        coalesce(po.po_supplier_id = b.supplier_id
                 AND pb.po_invoiced_net_to_date > po.po_net_amount * (1 + CAST(getvariable('price_tolerance') AS DECIMAL(18, 4))), FALSE)
                                                                     AS flag_po_overbilled,
        coalesce(po.po_type = 'goods' AND po.po_supplier_id = b.supplier_id AND gr.gr_id IS NULL, FALSE)
                                                                     AS flag_goods_receipt_missing,
        coalesce(lc.any_quantity_exceeds_accepted, FALSE)            AS flag_quantity_exceeds_accepted,
        coalesce(lc.any_partial_delivery, FALSE)                     AS flag_partial_delivery,
        -- Duplicates
        coalesce(d.dup_by_number, d.dup_by_amount) IS NOT NULL       AS flag_duplicate_candidate,
        -- Dates, overdue
        b.dq_due_before_invoice_date                                 AS flag_due_before_invoice_date,
        coalesce((b.payment_date IS NOT NULL AND b.payment_date > b.due_date)
                 OR (b.payment_status NOT IN ('paid', 'not_payable') AND b.due_date < snap.snapshot_date), FALSE)
                                                                     AS flag_overdue,
        -- Approval relationship
        coalesce(a.any_approval_sla_breached, FALSE)                 AS flag_approval_sla_breached,
        CASE b.approval_status
            WHEN 'approved'          THEN coalesce(a.approvals_approved, 0) = 0 OR coalesce(a.approvals_pending, 0) > 0
            WHEN 'rejected'          THEN coalesce(a.approvals_rejected, 0) = 0
            WHEN 'pending'           THEN coalesce(a.approvals_pending, 0) = 0
            WHEN 'not_required'      THEN coalesce(a.approval_steps, 0) > 0
            WHEN 'not_yet_requested' THEN coalesce(a.approval_steps, 0) > 0
            ELSE TRUE
        END                                                          AS flag_approval_status_inconsistent,
        -- Payment relationship
        CASE b.payment_status
            WHEN 'paid'           THEN coalesce(p.payments_executed, 0) <> 1
            WHEN 'scheduled'      THEN coalesce(p.payment_records, 0) = 0
            WHEN 'payment_failed' THEN coalesce(p.payments_returned, 0) = 0
            ELSE coalesce(p.payments_executed, 0) > 0
        END                                                          AS flag_payment_status_inconsistent,
        coalesce(p.any_payment_amount_mismatch, FALSE)               AS flag_payment_amount_mismatch,
        coalesce(p.any_duplicate_payment_reference, FALSE)           AS flag_duplicate_payment_reference,
        coalesce(p.payments_returned, 0) > 0                         AS flag_payment_returned
    FROM base b
    CROSS JOIN snap
    LEFT JOIN po            ON po.invoice_id = b.invoice_id
    LEFT JOIN po_billing pb ON pb.invoice_id = b.invoice_id
    LEFT JOIN gr            ON gr.invoice_id = b.invoice_id
    LEFT JOIN line_checks lc ON lc.invoice_id = b.invoice_id
    LEFT JOIN dup d         ON d.invoice_id = b.invoice_id
    LEFT JOIN appr a        ON a.invoice_id = b.invoice_id
    LEFT JOIN pay p         ON p.invoice_id = b.invoice_id
)
SELECT
    *,
    -- Number of business-anomaly indicators raised (partial delivery is informational, not counted).
    (  CAST(flag_supplier_unknown AS INTEGER) + CAST(flag_supplier_not_active AS INTEGER)
     + CAST(flag_supplier_master_incomplete AS INTEGER) + CAST(flag_supplier_name_mismatch AS INTEGER)
     + CAST(flag_vat_id_mismatch AS INTEGER) + CAST(flag_vat_id_missing AS INTEGER)
     + CAST(flag_vat_id_format_invalid AS INTEGER) + CAST(flag_iban_invalid AS INTEGER)
     + CAST(flag_iban_mismatch_master AS INTEGER) + CAST(flag_vat_rate_unexpected AS INTEGER)
     + CAST(flag_vat_amount_mismatch AS INTEGER) + CAST(flag_gross_amount_mismatch AS INTEGER)
     + CAST(flag_line_total_mismatch AS INTEGER) + CAST(flag_line_arithmetic_error AS INTEGER)
     + CAST(flag_currency_differs_from_supplier AS INTEGER) + CAST(flag_currency_differs_from_po AS INTEGER)
     + CAST(flag_po_reference_missing AS INTEGER) + CAST(flag_po_not_found AS INTEGER)
     + CAST(flag_po_supplier_mismatch AS INTEGER) + CAST(flag_price_variance AS INTEGER)
     + CAST(flag_line_without_po_line AS INTEGER) + CAST(flag_po_overbilled AS INTEGER)
     + CAST(flag_goods_receipt_missing AS INTEGER) + CAST(flag_quantity_exceeds_accepted AS INTEGER)
     + CAST(flag_duplicate_candidate AS INTEGER) + CAST(flag_due_before_invoice_date AS INTEGER)
     + CAST(flag_overdue AS INTEGER) + CAST(flag_approval_sla_breached AS INTEGER)
     + CAST(flag_approval_status_inconsistent AS INTEGER) + CAST(flag_payment_status_inconsistent AS INTEGER)
     + CAST(flag_payment_amount_mismatch AS INTEGER) + CAST(flag_duplicate_payment_reference AS INTEGER)
     + CAST(flag_payment_returned AS INTEGER)
    )                                                                AS exception_flag_count
FROM assembled;
