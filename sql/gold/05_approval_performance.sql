-- =============================================================================
-- Gold: approval delays.
-- duration_hours = assigned -> decided (decided steps only).
-- open_age_hours = assigned -> snapshot end (pending steps only).
-- is_delayed     = open longer than the approval SLA (decided late or still pending past SLA).
-- =============================================================================

-- dataset: gold.approval_performance
-- description: Approval steps with approver, department, duration, pending age, SLA breach and invoice context.
-- grain: one row per approval step (approval_id)
CREATE OR REPLACE TABLE gold.approval_performance AS
SELECT
    a.approval_id,
    a.invoice_id,
    a.employee_id,
    e.employee_name                                                 AS approver_name,
    e.department_id                                                 AS approver_department_id,
    e.department_name                                               AS approver_department_name,
    a.approval_role,
    a.approval_level,
    a.step_number,
    a.assigned_at,
    a.decided_at,
    CAST(date_trunc('month', a.assigned_at) AS DATE)                AS assigned_month,
    a.outcome,
    a.escalation_status,
    a.escalated_to_employee_id,
    a.is_pending,
    CASE WHEN NOT a.is_pending THEN a.elapsed_hours END             AS duration_hours,
    CASE WHEN a.is_pending THEN a.elapsed_hours END                 AS open_age_hours,
    CAST(getvariable('approval_sla_days') AS INTEGER) * 24          AS sla_hours,
    a.dq_sla_breached                                               AS is_delayed,
    i.currency,
    i.gross_amount,
    i.cost_center
FROM silver.approvals a
LEFT JOIN gold.dim_employee e ON e.employee_id = a.employee_id
LEFT JOIN silver.invoices i   ON i.invoice_id = a.invoice_id;

-- dataset: gold.approval_summary
-- description: Approval volumes, outcomes, durations (avg, median, p90), pending and delayed steps by approver department, role and level.
-- grain: one row per approver department, approval role and approval level
CREATE OR REPLACE TABLE gold.approval_summary AS
SELECT
    approver_department_id,
    any_value(approver_department_name)                                       AS approver_department_name,
    approval_role,
    approval_level,
    count(*)                                                                  AS approval_steps,
    count(CASE WHEN NOT is_pending THEN 1 END)                           AS decided_steps,
    count(CASE WHEN is_pending THEN 1 END)                               AS pending_steps,
    count(CASE WHEN is_delayed THEN 1 END)                               AS delayed_steps,
    round(count(CASE WHEN is_delayed THEN 1 END) * 1.0 / count(*), 4)    AS delayed_rate,
    count(CASE WHEN outcome = 'approved' THEN 1 END)                     AS approved_steps,
    count(CASE WHEN outcome = 'rejected' THEN 1 END)                     AS rejected_steps,
    count(CASE WHEN outcome = 'escalated' THEN 1 END)                    AS escalated_steps,
    count(CASE WHEN escalation_status = 'reminder_sent' THEN 1 END)      AS reminder_steps,
    round(avg(duration_hours), 2)                                             AS avg_duration_hours,
    round(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_hours), 2)     AS median_duration_hours,
    round(percentile_cont(0.9) WITHIN GROUP (ORDER BY duration_hours), 2)     AS p90_duration_hours,
    round(max(duration_hours), 2)                                             AS max_duration_hours,
    round(max(open_age_hours), 2)                                             AS max_open_age_hours
FROM gold.approval_performance
GROUP BY approver_department_id, approval_role, approval_level;
