-- =============================================================================
-- Silver: process events (one case per invoice). Events are never added,
-- removed or re-ordered: rework and exception sequences stay as recorded.
-- Grain: one row per source event.
-- =============================================================================

CREATE OR REPLACE TABLE silver.process_events AS
WITH e AS (
    SELECT
        silver.std_id(event_id)                        AS event_id,
        silver.std_id(case_id)                         AS case_id,
        silver.std_id(invoice_id)                      AS invoice_id,
        silver.std_text(activity)                      AS activity,
        TRY_CAST("timestamp" AS TIMESTAMP)             AS event_timestamp,
        silver.std_id(department_id)                   AS department_id,
        silver.std_id(employee_id)                     AS employee_id,
        silver.std_text(role)                          AS role,
        silver.std_code(outcome)                       AS outcome,
        silver.std_id(supplier_id)                     AS supplier_id,
        silver.std_code(exception_category)            AS exception_category,
        silver.std_text(source_system)                 AS source_system,
        silver.std_text(description)                   AS description,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.process_events
),
ordered AS (
    SELECT
        e.*,
        -- Stable order within a case: timestamp, then event id (ties keep source order).
        row_number() OVER (PARTITION BY case_id ORDER BY event_timestamp, event_id)            AS case_event_sequence,
        row_number() OVER (PARTITION BY case_id, activity ORDER BY event_timestamp, event_id)  AS activity_occurrence,
        lag(event_timestamp) OVER (PARTITION BY case_id ORDER BY event_timestamp, event_id)    AS previous_event_timestamp,
        lag(activity) OVER (PARTITION BY case_id ORDER BY event_timestamp, event_id)           AS previous_activity
    FROM e
),
snap AS (
    SELECT CAST(snapshot_date AS TIMESTAMP) + INTERVAL 1 DAY - INTERVAL 1 SECOND AS snapshot_end
    FROM silver.company LIMIT 1
)
SELECT
    o.*,
    round(date_diff('second', o.previous_event_timestamp, o.event_timestamp) / 3600.0, 4)
                                                                        AS hours_since_previous_event,
    -- Manual = performed by a named employee (not the system, not the supplier).
    (o.employee_id IS NOT NULL AND o.role NOT IN ('System', 'Supplier')) AS is_manual,
    o.role = 'System'                                                   AS is_system,
    o.activity_occurrence > 1                                           AS is_repeat_activity,
    coalesce(o.supplier_id <> i.supplier_id, FALSE)                     AS dq_supplier_differs_from_invoice,
    (o.activity = 'Exception detected' AND o.exception_category IS NULL) AS dq_exception_without_category,
    coalesce(o.event_timestamp > snap.snapshot_end, FALSE)              AS dq_after_snapshot
FROM ordered o
CROSS JOIN snap
LEFT JOIN silver.invoices i ON i.invoice_id = o.invoice_id;
