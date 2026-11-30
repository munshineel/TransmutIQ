-- =============================================================================
-- Stage 3 Gold: rework from actual event sequences.
-- Rework = an activity that occurs more than once in a case (activity_occurrence > 1);
-- sequential approval levels (Stufe 1, 2, 3) are policy and do not count as repeats,
-- grouped into categories (mirrors transmutiq.discovery.vocabulary.REWORK_CATEGORIES).
-- Loops: a self-loop (A -> A) or a loop-back (B -> A where A already occurred earlier
-- in the same case), e.g. 'Invoice corrected -> Invoice validated'.
-- =============================================================================

-- dataset: gold.process_rework_analysis
-- description: Per activity: rework category, cases with a repeat, repeat events, maximum occurrences in one case and share of the activity's cases.
-- grain: one row per activity
CREATE OR REPLACE TABLE gold.process_rework_analysis AS
WITH cat(activity, rework_category) AS (
    VALUES
        ('Invoice validated', 'repeated_validation'),
        ('Invoice registered', 'repeated_registration'),
        ('Supplier contacted', 'repeated_supplier_clarification'),
        ('Clarification received', 'repeated_supplier_clarification'),
        ('Approval requested', 'repeated_approval_request'),
        ('Approval completed', 'repeated_approval_request'),
        ('PO matched', 'repeated_po_matching'),
        ('Goods receipt matched', 'repeated_po_matching'),
        ('Invoice corrected', 'invoice_correction'),
        ('Exception detected', 'repeated_exception_handling'),
        ('Payment status requested', 'repeated_payment_enquiry')
),
per_case AS (
    SELECT case_id, activity,
           count(CASE WHEN is_repeat_activity THEN 1 END)                     AS repeats,
           max(activity_occurrence)                                           AS max_occurrence
    FROM gold.process_event_log GROUP BY case_id, activity
)
SELECT
    p.activity,
    coalesce(c.rework_category, 'other_repetition')                           AS rework_category,
    count(*)                                                                  AS case_count,
    count(CASE WHEN p.repeats > 0 THEN 1 END)                                 AS cases_with_rework,
    CAST(sum(p.repeats) AS BIGINT)                                            AS rework_event_count,
    max(p.max_occurrence)                                                     AS max_occurrences_in_case,
    round(count(CASE WHEN p.repeats > 0 THEN 1 END) * 1.0 / count(*), 4)      AS share_of_activity_cases
FROM per_case p
LEFT JOIN cat c ON c.activity = p.activity
GROUP BY p.activity, coalesce(c.rework_category, 'other_repetition');

-- dataset: gold.process_rework_loops
-- description: Observed rework loops: self-loops (A -> A) and loop-backs into an activity already seen in the case, with occurrences and cases.
-- grain: one row per loop type, from_activity and to_activity
CREATE OR REPLACE TABLE gold.process_rework_loops AS
SELECT
    CASE WHEN l.previous_activity = l.activity THEN 'self_loop' ELSE 'loop_back' END AS loop_type,
    l.previous_activity                                                       AS from_activity,
    l.activity                                                                AS to_activity,
    count(*)                                                                  AS loop_count,
    count(DISTINCT l.case_id)                                                 AS case_count,
    round(median(l.hours_since_previous_event), 2)                            AS median_hours
FROM gold.process_event_log l
WHERE l.is_repeat_activity AND l.previous_activity IS NOT NULL
GROUP BY 1, l.previous_activity, l.activity;

-- dataset: gold.process_rework_department
-- description: Repeat events and affected cases per department and rework category (department of the repeated event).
-- grain: one row per department and rework category
CREATE OR REPLACE TABLE gold.process_rework_department AS
WITH cat AS (
    SELECT activity, rework_category FROM gold.process_rework_analysis
)
SELECT
    coalesce(l.department_id, 'UNKNOWN')                                      AS department_id,
    coalesce(l.department_name, 'Unknown')                                    AS department_name,
    c.rework_category,
    count(*)                                                                  AS rework_event_count,
    count(DISTINCT l.case_id)                                                 AS case_count
FROM gold.process_event_log l
JOIN cat c ON c.activity = l.activity
WHERE l.is_repeat_activity
GROUP BY coalesce(l.department_id, 'UNKNOWN'), coalesce(l.department_name, 'Unknown'), c.rework_category;

-- dataset: gold.process_rework_summary
-- description: Rework per category: cases affected, share of all cases and repeat events.
-- grain: one row per rework category
CREATE OR REPLACE TABLE gold.process_rework_summary AS
WITH per_case AS (
    SELECT l.case_id, c.rework_category, count(*) AS repeats
    FROM gold.process_event_log l
    JOIN gold.process_rework_analysis c ON c.activity = l.activity
    WHERE l.is_repeat_activity
    GROUP BY l.case_id, c.rework_category
)
SELECT
    rework_category,
    count(DISTINCT case_id)                                                   AS cases_with_rework,
    round(count(DISTINCT case_id) * 1.0 / (SELECT count(DISTINCT case_id) FROM gold.process_event_log), 4)
                                                                              AS share_of_cases,
    CAST(sum(repeats) AS BIGINT)                                              AS rework_event_count
FROM per_case
GROUP BY rework_category;
