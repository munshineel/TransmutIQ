-- =============================================================================
-- Stage 3 Gold: discovered events and the mined event log.
-- Input: discovery.event_log, written by transmutiq.discovery (operational events
-- from silver.process_events plus events extracted from e-mails and tickets,
-- normalised and validated; nothing removed). Ground-truth labels are never an input.
-- Sequence order within a case: timestamp, source priority (operational first), event id.
-- =============================================================================

-- dataset: gold.discovered_events
-- description: Every operational and extracted process event with provenance, timestamp quality, validation status and whether it entered the mining log.
-- grain: one row per event (event_id)
CREATE OR REPLACE TABLE gold.discovered_events AS
SELECT
    e.* EXCLUDE (source_priority),
    d.name                                                                    AS department_name,
    s.category                                                                AS supplier_category
FROM discovery.event_log e
LEFT JOIN silver.departments d ON d.department_id = e.department_id
LEFT JOIN silver.suppliers s ON s.supplier_id = e.supplier_id;

-- dataset: gold.process_event_log
-- description: The event log used for process mining (include_in_mining events only) with case sequence, previous/next activity and inter-event time.
-- grain: one row per mined event (event_id)
CREATE OR REPLACE TABLE gold.process_event_log AS
WITH m AS (
    SELECT * FROM discovery.event_log WHERE include_in_mining
),
o AS (
    SELECT
        m.*,
        row_number() OVER w                                                   AS case_event_sequence,
        -- a repeat = same activity again in the case; for approvals, the same approval level again
        -- (a level-2 request after level 1 is the approval policy, not rework)
        row_number() OVER (PARTITION BY case_id, activity, coalesce(approval_level, 0)
                           ORDER BY event_timestamp, source_priority, event_id) AS activity_occurrence,
        lag(activity) OVER w                                                  AS previous_activity,
        lag(event_timestamp) OVER w                                           AS previous_event_timestamp,
        lead(activity) OVER w                                                 AS next_activity
    FROM m
    WINDOW w AS (PARTITION BY case_id ORDER BY event_timestamp, source_priority, event_id)
)
SELECT
    o.event_id, o.case_id, o.invoice_id, o.supplier_id, o.activity, o.event_timestamp,
    CAST(date_trunc('month', o.event_timestamp) AS DATE)                      AS event_month,
    o.department_id, d.name                                                   AS department_name,
    o.employee_id, o.employee_role, o.performer_type, o.outcome, o.exception_category,
    s.category                                                                AS supplier_category,
    o.source_type, o.source_record_id, o.source_system, o.extraction_method, o.confidence,
    o.timestamp_quality, o.validation_status, o.source_priority, o.approval_level,
    o.case_event_sequence, o.activity_occurrence,
    o.activity_occurrence > 1                                                 AS is_repeat_activity,
    o.previous_activity, o.next_activity, o.previous_event_timestamp,
    round(date_diff('second', o.previous_event_timestamp, o.event_timestamp) / 3600.0, 4)
                                                                              AS hours_since_previous_event
FROM o
LEFT JOIN silver.departments d ON d.department_id = o.department_id
LEFT JOIN silver.suppliers s ON s.supplier_id = o.supplier_id;
