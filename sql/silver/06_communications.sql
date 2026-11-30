-- =============================================================================
-- Silver: e-mails and support tickets. Free text is kept verbatim apart from
-- trimming and CRLF -> LF normalisation. Entity references are standardised only;
-- no references are inferred from text (that is Stage 3 / Stage 7 work).
-- =============================================================================

CREATE OR REPLACE TABLE silver.emails AS
SELECT
    silver.std_id(email_id)                            AS email_id,
    silver.std_id(thread_id)                           AS thread_id,
    TRY_CAST("timestamp" AS TIMESTAMP)                 AS sent_at,
    silver.std_code(direction)                         AS direction,
    silver.std_text(sender_name)                       AS sender_name,
    lower(silver.std_text(sender_address))             AS sender_address,
    silver.std_text(recipient_name)                    AS recipient_name,
    lower(silver.std_text(recipient_address))          AS recipient_address,
    silver.std_text(subject)                           AS subject,
    silver.std_long_text(body)                         AS body,
    silver.std_code(language)                          AS language,
    silver.std_id(department_id)                       AS department_id,
    silver.std_id(related_supplier_id)                 AS related_supplier_id,
    silver.std_id(related_invoice_id)                  AS related_invoice_id,
    silver.std_code(category)                          AS category,
    silver.std_text(attachment_name)                   AS attachment_name,
    _source_row_number                                 AS _bronze_row_id,
    _ingestion_id
FROM bronze.emails;

CREATE OR REPLACE TABLE silver.support_tickets AS
WITH t AS (
    SELECT
        silver.std_id(ticket_id)                       AS ticket_id,
        TRY_CAST(created_at AS TIMESTAMP)              AS created_at,
        TRY_CAST(closed_at AS TIMESTAMP)               AS closed_at,
        silver.std_code(category)                      AS category,
        silver.std_code(priority)                      AS priority,
        silver.std_code(status)                        AS status,
        silver.std_code(channel)                       AS channel,
        silver.std_text(requester_name)                AS requester_name,
        silver.std_text(subject)                       AS subject,
        silver.std_long_text(description)              AS description,
        silver.std_long_text(resolution)               AS resolution,
        silver.std_id(department_id)                   AS department_id,
        silver.std_id(assigned_employee_id)            AS assigned_employee_id,
        silver.std_id(related_invoice_id)              AS related_invoice_id,
        silver.std_id(related_supplier_id)             AS related_supplier_id,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.support_tickets
)
SELECT
    t.*,
    round(date_diff('second', created_at, closed_at) / 3600.0, 2)      AS resolution_hours,
    coalesce(closed_at < created_at, FALSE)                             AS dq_closed_before_created
FROM t;
