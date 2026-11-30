-- =============================================================================
-- Silver: approvals and payments (simulated).
-- Parameters (set by the pipeline): getvariable('approval_sla_days').
-- Snapshot: silver.company.snapshot_date (end of day) is the "as of" time of the data.
-- =============================================================================

CREATE OR REPLACE TABLE silver.approvals AS
WITH a AS (
    SELECT
        silver.std_id(approval_id)                     AS approval_id,
        silver.std_id(invoice_id)                      AS invoice_id,
        silver.std_id(employee_id)                     AS employee_id,
        silver.std_code(approval_role)                 AS approval_role,
        TRY_CAST(approval_level AS INTEGER)            AS approval_level,
        TRY_CAST(step_number AS INTEGER)               AS step_number,
        TRY_CAST(assigned_at AS TIMESTAMP)             AS assigned_at,
        TRY_CAST(decided_at AS TIMESTAMP)              AS decided_at,
        silver.std_code(outcome)                       AS outcome,
        silver.std_long_text(comments)                 AS comments,
        silver.std_code(escalation_status)             AS escalation_status,
        silver.std_id(escalated_to_employee_id)        AS escalated_to_employee_id,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.approvals
),
snap AS (
    SELECT CAST(snapshot_date AS TIMESTAMP) + INTERVAL 1 DAY - INTERVAL 1 SECOND AS snapshot_end
    FROM silver.company LIMIT 1
)
SELECT
    a.*,
    a.decided_at IS NULL                                                AS is_pending,
    -- Hours from assignment to decision; for pending steps, to the snapshot (open age).
    round(date_diff('second', a.assigned_at, coalesce(a.decided_at, snap.snapshot_end)) / 3600.0, 2)
                                                                        AS elapsed_hours,
    coalesce(date_diff('second', a.assigned_at, coalesce(a.decided_at, snap.snapshot_end))
             > CAST(getvariable('approval_sla_days') AS INTEGER) * 86400, FALSE)
                                                                        AS dq_sla_breached,
    coalesce(a.decided_at < a.assigned_at, FALSE)                       AS dq_decided_before_assigned,
    (a.decided_at IS NOT NULL AND a.outcome = 'pending')
        OR (a.decided_at IS NULL AND a.outcome <> 'pending')            AS dq_outcome_inconsistent
FROM a CROSS JOIN snap;

CREATE OR REPLACE TABLE silver.payments AS
WITH p AS (
    SELECT
        silver.std_id(payment_id)                      AS payment_id,
        silver.std_id(invoice_id)                      AS invoice_id,
        silver.std_id(supplier_id)                     AS supplier_id,
        silver.std_id(payment_run_id)                  AS payment_run_id,
        silver.std_id(payment_reference)               AS payment_reference,
        silver.std_text(remittance_information)        AS remittance_information,
        TRY_CAST(scheduled_date AS DATE)               AS scheduled_date,
        TRY_CAST(payment_date AS DATE)                 AS payment_date,
        TRY_CAST(amount AS DECIMAL(18, 2))             AS amount,
        TRY_CAST(discount_amount AS DECIMAL(18, 2))    AS discount_amount,
        silver.std_currency(currency)                  AS currency,
        silver.std_code(status)                        AS status,
        silver.std_code(method)                        AS method,
        silver.std_iban(iban_used)                     AS iban_used,
        silver.std_id(simulated_bank_reference)        AS simulated_bank_reference,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.payments
),
ranked AS (
    SELECT p.*,
           row_number() OVER (PARTITION BY payment_reference ORDER BY payment_id) AS reference_occurrence,
           first_value(payment_id) OVER (PARTITION BY payment_reference ORDER BY payment_id) AS first_payment_id
    FROM p
)
SELECT
    r.* EXCLUDE (reference_occurrence, first_payment_id),
    CASE WHEN r.reference_occurrence > 1 THEN r.first_payment_id END    AS reference_first_used_by,
    r.reference_occurrence > 1                                          AS dq_duplicate_payment_reference,
    coalesce(NOT silver.iban_is_valid(r.iban_used), FALSE)              AS dq_iban_invalid,
    coalesce(r.iban_used <> m.iban, FALSE)                              AS dq_iban_differs_from_master,
    coalesce(r.status = 'returned', FALSE)                              AS dq_returned,
    coalesce(r.payment_date < r.scheduled_date, FALSE)                  AS dq_paid_before_scheduled,
    coalesce(r.supplier_id <> i.supplier_id, FALSE)                     AS dq_supplier_differs_from_invoice,
    coalesce(r.currency <> i.currency, FALSE)                           AS dq_currency_differs_from_invoice,
    -- Amount paid plus cash discount taken must equal the invoice gross amount.
    coalesce(r.amount + r.discount_amount <> i.gross_amount, FALSE)     AS dq_amount_differs_from_invoice
FROM ranked r
LEFT JOIN silver.invoices i ON i.invoice_id = r.invoice_id
LEFT JOIN silver.supplier_master_records m ON m.supplier_id = r.supplier_id;
