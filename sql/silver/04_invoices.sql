-- =============================================================================
-- Silver: invoices and invoice line items.
-- Grain: one row per source record (suspicious invoices are kept and flagged).
-- Cross-table invoice checks live in silver.invoice_validation (08_invoice_validation.sql).
-- =============================================================================

CREATE OR REPLACE TABLE silver.invoices AS
WITH i AS (
    SELECT
        silver.std_id(invoice_id)                      AS invoice_id,
        silver.std_text(invoice_number)                AS invoice_number,
        silver.invoice_number_key(invoice_number)      AS invoice_number_normalized,
        silver.std_id(supplier_id)                     AS supplier_id,
        TRY_CAST(invoice_date AS DATE)                 AS invoice_date,
        TRY_CAST(received_date AS DATE)                AS received_date,
        TRY_CAST(due_date AS DATE)                     AS due_date,
        TRY_CAST(vat_rate AS DECIMAL(18, 4))           AS vat_rate,
        silver.std_id(po_reference)                    AS po_reference,
        silver.std_id(delivery_note_reference)         AS delivery_note_reference,
        silver.std_text(supplier_name_on_invoice)      AS supplier_name_on_invoice,
        silver.std_vat_id(supplier_vat_id_on_invoice)  AS supplier_vat_id_on_invoice,
        silver.std_iban(supplier_iban_on_invoice)      AS supplier_iban_on_invoice,
        upper(silver.std_text(payment_terms_code))     AS payment_terms_code,
        silver.std_text(payment_terms_text)            AS payment_terms_text,
        silver.std_text(description)                   AS description,
        silver.std_code(invoice_format)                AS invoice_format,
        silver.std_code(channel)                       AS channel,
        silver.std_code(language)                      AS language,
        silver.std_id(cost_center)                     AS cost_center,
        silver.std_code(processing_status)             AS processing_status,
        silver.std_code(approval_status)               AS approval_status,
        silver.std_code(payment_status)                AS payment_status,
        silver.std_code(hold_reason)                   AS hold_reason,
        TRY_CAST(posting_date AS DATE)                 AS posting_date,
        TRY_CAST(payment_date AS DATE)                 AS payment_date,
        silver.std_currency(currency)                  AS currency,
        TRY_CAST(net_amount AS DECIMAL(18, 2))         AS net_amount,
        TRY_CAST(vat_amount AS DECIMAL(18, 2))         AS vat_amount,
        TRY_CAST(gross_amount AS DECIMAL(18, 2))       AS gross_amount,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.invoices
)
SELECT
    i.*,
    coalesce(vat_amount <> silver.money(net_amount * vat_rate), FALSE)  AS dq_vat_amount_mismatch,
    coalesce(gross_amount <> net_amount + vat_amount, FALSE)            AS dq_gross_amount_mismatch,
    coalesce(due_date < invoice_date, FALSE)                            AS dq_due_before_invoice_date,
    coalesce(received_date < invoice_date, FALSE)                       AS dq_received_before_invoice_date,
    po_reference IS NULL                                                AS dq_missing_po_reference,
    supplier_vat_id_on_invoice IS NULL                                  AS dq_missing_vat_id,
    coalesce(NOT silver.vat_id_format_valid(supplier_vat_id_on_invoice), FALSE)
                                                                        AS dq_vat_id_format_invalid,
    coalesce(NOT silver.iban_is_valid(supplier_iban_on_invoice), FALSE) AS dq_iban_invalid,
    coalesce(net_amount <= 0 OR gross_amount <= 0, FALSE)               AS dq_non_positive_amount
FROM i;

CREATE OR REPLACE TABLE silver.invoice_line_items AS
WITH l AS (
    SELECT
        silver.std_id(line_id)                         AS line_id,
        silver.std_id(invoice_id)                      AS invoice_id,
        TRY_CAST(po_line_number AS INTEGER)            AS po_line_number,
        TRY_CAST(line_number AS INTEGER)               AS line_number,
        silver.std_text(description)                   AS description,
        TRY_CAST(quantity AS DECIMAL(18, 3))           AS quantity,
        silver.std_text(unit)                          AS unit,
        TRY_CAST(unit_price AS DECIMAL(18, 2))         AS unit_price,
        TRY_CAST(net_amount AS DECIMAL(18, 2))         AS net_amount,
        TRY_CAST(vat_rate AS DECIMAL(18, 4))           AS vat_rate,
        TRY_CAST(vat_amount AS DECIMAL(18, 2))         AS vat_amount,
        TRY_CAST(gross_amount AS DECIMAL(18, 2))       AS gross_amount,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.invoice_line_items
)
SELECT
    l.*,
    silver.money(quantity * unit_price)                                 AS expected_net_amount,
    coalesce(net_amount <> silver.money(quantity * unit_price), FALSE)  AS dq_net_amount_mismatch,
    coalesce(vat_amount <> silver.money(net_amount * vat_rate), FALSE)  AS dq_vat_amount_mismatch,
    coalesce(gross_amount <> net_amount + vat_amount, FALSE)            AS dq_gross_amount_mismatch
FROM l;
