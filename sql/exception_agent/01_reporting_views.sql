-- Stage 6 exception agent: reporting views over the append-only result tables.
-- The tables are written by src/transmutiq/agents/audit.py; these views only read them.
-- Every view uses the latest assessment per invoice (a re-run appends, it never overwrites).

-- dataset: v_latest_assessments
-- description: Latest agent assessment per invoice (or Stage 5 document).
-- grain: one row per invoice_key
CREATE OR REPLACE VIEW exception_agent.v_latest_assessments AS
SELECT *
FROM exception_agent.agent_assessments
QUALIFY row_number() OVER (PARTITION BY invoice_key ORDER BY processed_at DESC, audit_id DESC) = 1;

-- dataset: v_decision_summary
-- description: Simulated decisions of the latest assessments with average risk score.
-- grain: one row per source and decision
CREATE OR REPLACE VIEW exception_agent.v_decision_summary AS
SELECT source, decision, count(*) AS invoices, round(avg(risk_score), 1) AS avg_risk_score,
       sum(CASE WHEN critical_finding_count > 0 THEN 1 ELSE 0 END) AS with_critical_findings
FROM exception_agent.v_latest_assessments
GROUP BY source, decision;

-- dataset: v_rule_summary
-- description: Findings per rule in the latest assessments.
-- grain: one row per rule
CREATE OR REPLACE VIEW exception_agent.v_rule_summary AS
SELECT f.rule, f.check_name, f.severity, max(f.risk_points) AS risk_points, bool_or(f.blocks_approval) AS blocks_approval,
       count(*) AS findings, count(DISTINCT f.invoice_key) AS invoices
FROM exception_agent.agent_findings f
JOIN exception_agent.v_latest_assessments a USING (audit_id)
GROUP BY f.rule, f.check_name, f.severity;

-- dataset: v_match_summary
-- description: Two-way, goods-receipt and three-way match statuses of the latest assessments.
-- grain: one row per match type and status
CREATE OR REPLACE VIEW exception_agent.v_match_summary AS
SELECT m.match_type, m.status, count(*) AS invoices, sum(m.matched_amount) AS matched_amount,
       sum(m.amount_discrepancy) AS amount_discrepancy
FROM exception_agent.agent_match_results m
JOIN exception_agent.v_latest_assessments a USING (audit_id)
GROUP BY m.match_type, m.status;

-- dataset: v_open_reviews
-- description: Assessments waiting for a human reviewer, most urgent first.
-- grain: one row per pending audit_id
CREATE OR REPLACE VIEW exception_agent.v_open_reviews AS
SELECT q.audit_id, q.invoice_key, q.agent_decision, q.priority, a.risk_score, a.supplier_name, a.invoice_number,
       a.critical_finding_count, q.queued_at
FROM exception_agent.agent_review_queue q
JOIN exception_agent.agent_assessments a USING (audit_id)
WHERE q.status = 'pending';
