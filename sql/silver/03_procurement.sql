-- =============================================================================
-- Silver: purchase orders, PO lines, goods receipts, goods receipt lines.
-- Grain: one row per source record. Procurement anomalies are flagged, not fixed.
-- =============================================================================

CREATE OR REPLACE TABLE silver.purchase_orders AS
SELECT
    silver.std_id(po_id)                               AS po_id,
    silver.std_id(po_number)                           AS po_number,
    silver.std_id(supplier_id)                         AS supplier_id,
    silver.std_code(po_type)                           AS po_type,
    TRY_CAST(order_date AS DATE)                       AS order_date,
    TRY_CAST(expected_delivery_date AS DATE)           AS expected_delivery_date,
    silver.std_id(buyer_employee_id)                   AS buyer_employee_id,
    silver.std_id(requester_employee_id)               AS requester_employee_id,
    silver.std_id(department_id)                       AS department_id,
    silver.std_id(cost_center)                         AS cost_center,
    upper(silver.std_text(payment_terms_code))         AS payment_terms_code,
    silver.std_code(status)                            AS status,
    silver.std_text(description)                       AS description,
    silver.std_currency(currency)                      AS currency,
    TRY_CAST(net_amount AS DECIMAL(18, 2))             AS net_amount,
    TRY_CAST(vat_amount AS DECIMAL(18, 2))             AS vat_amount,
    TRY_CAST(gross_amount AS DECIMAL(18, 2))           AS gross_amount,
    _source_row_number                                 AS _bronze_row_id,
    _ingestion_id
FROM bronze.purchase_orders;

CREATE OR REPLACE TABLE silver.purchase_order_line_items AS
WITH l AS (
    SELECT
        silver.std_id(po_line_id)                      AS po_line_id,
        silver.std_id(po_id)                           AS po_id,
        silver.std_text(material_number)               AS material_number,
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
    FROM bronze.purchase_order_line_items
)
SELECT
    l.*,
    coalesce(net_amount <> silver.money(quantity * unit_price)
             OR vat_amount <> silver.money(net_amount * vat_rate)
             OR gross_amount <> net_amount + vat_amount, FALSE)          AS dq_line_arithmetic_error
FROM l;

CREATE OR REPLACE TABLE silver.goods_receipts AS
WITH g AS (
    SELECT
        silver.std_id(gr_id)                           AS gr_id,
        silver.std_id(gr_number)                       AS gr_number,
        silver.std_id(po_id)                           AS po_id,
        silver.std_id(supplier_id)                     AS supplier_id,
        silver.std_id(delivery_note_number)            AS delivery_note_number,
        TRY_CAST(receipt_date AS DATE)                 AS receipt_date,
        TRY_CAST(posting_date AS DATE)                 AS posting_date,
        silver.std_id(receiving_employee_id)           AS receiving_employee_id,
        silver.std_text(warehouse)                     AS warehouse,
        silver.std_code(inspection_status)             AS inspection_status,
        TRY_CAST(total_received_quantity AS DECIMAL(18, 3)) AS total_received_quantity,
        TRY_CAST(total_accepted_quantity AS DECIMAL(18, 3)) AS total_accepted_quantity,
        TRY_CAST(total_rejected_quantity AS DECIMAL(18, 3)) AS total_rejected_quantity,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.goods_receipts
)
SELECT
    g.*,
    coalesce(total_received_quantity <> total_accepted_quantity + total_rejected_quantity, FALSE)
                                                                         AS dq_quantity_inconsistent,
    coalesce(total_rejected_quantity > 0, FALSE)                         AS dq_has_rejections,
    coalesce(g.supplier_id <> po.supplier_id, FALSE)                     AS dq_supplier_differs_from_po
FROM g
LEFT JOIN silver.purchase_orders po ON po.po_id = g.po_id;

CREATE OR REPLACE TABLE silver.goods_receipt_line_items AS
WITH l AS (
    SELECT
        silver.std_id(gr_line_id)                      AS gr_line_id,
        silver.std_id(gr_id)                           AS gr_id,
        silver.std_id(po_line_id)                      AS po_line_id,
        TRY_CAST(line_number AS INTEGER)               AS line_number,
        silver.std_text(unit)                          AS unit,
        TRY_CAST(received_quantity AS DECIMAL(18, 3))  AS received_quantity,
        TRY_CAST(accepted_quantity AS DECIMAL(18, 3))  AS accepted_quantity,
        TRY_CAST(rejected_quantity AS DECIMAL(18, 3))  AS rejected_quantity,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.goods_receipt_line_items
)
SELECT
    l.*,
    pol.quantity                                                         AS ordered_quantity,
    coalesce(received_quantity <> accepted_quantity + rejected_quantity, FALSE)
                                                                         AS dq_quantity_inconsistent,
    -- Partial delivery: this receipt line delivered less than the PO line ordered.
    coalesce(received_quantity < pol.quantity, FALSE)                    AS dq_partial_delivery,
    coalesce(rejected_quantity > 0, FALSE)                               AS dq_has_rejections
FROM l
LEFT JOIN silver.purchase_order_line_items pol ON pol.po_line_id = l.po_line_id;
