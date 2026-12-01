"""Read-only data access for the application pages.

* Every dashboard query is a constant SQL string in :data:`QUERIES`; values are bound parameters.
* Connections are short-lived, ``read_only`` and opened with ``enable_external_access=false`` so no query can read
  files (the evaluation-label folder included) or modify the warehouse.
* The data-platform explorer lists tables from DuckDB's own catalogue; previews and downloads are limited to the
  approved analytical schemas in :data:`APPROVED_SCHEMAS` (no Bronze/Silver tables with bank details).
* A missing table raises :class:`DataUnavailable`, which pages show as an empty state with instructions.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from transmutiq.config.data_access import assert_operational_path

#: Schemas whose tables may be previewed and downloaded in the application.
APPROVED_SCHEMAS = frozenset({"gold", "simulation", "prioritization"})
APPROVED_VIEWS = frozenset({"exception_agent.v_decision_summary", "exception_agent.v_rule_summary",
                            "exception_agent.v_match_summary"})
_PARAM_TEXT = re.compile(r"^[A-Za-z0-9 _.:/-]{1,80}$")


class DataUnavailable(RuntimeError):
    """A required table or the warehouse itself is missing."""


QUERIES: dict[str, str] = {
    # --- executive overview ------------------------------------------------------------------------------
    "ov_counts": ("SELECT count(*) AS invoices, count(DISTINCT supplier_id) AS invoicing_suppliers, "
                  "(SELECT count(*) FROM silver.suppliers) AS suppliers FROM gold.fact_invoice"),
    "ov_value_by_currency": ("SELECT currency, count(*) AS invoices, sum(gross_amount) AS gross_amount "
                             "FROM gold.fact_invoice GROUP BY currency ORDER BY invoices DESC"),
    "ov_monthly": ("SELECT invoice_month, currency, invoice_count, gross_amount, paid_invoice_count, "
                   "exception_invoice_count, avg_days_receipt_to_payment FROM gold.monthly_finance "
                   "ORDER BY invoice_month, currency"),
    "ov_status": ("SELECT processing_status, count(*) AS invoices FROM gold.fact_invoice GROUP BY 1 "
                  "ORDER BY invoices DESC"),
    "ov_cycle": ("SELECT stage, invoices_measured, median_hours, avg_hours, p90_hours "
                 "FROM gold.processing_time_summary ORDER BY stage_order"),
    "ov_decisions": ("SELECT decision, count(*) AS invoices, avg(risk_score) AS avg_risk_score "
                     "FROM exception_agent.v_latest_assessments WHERE source = 'operational_record' "
                     "GROUP BY decision ORDER BY invoices DESC"),
    "ov_decisions_monthly": (
        "SELECT f.invoice_month, CASE WHEN a.decision = 'APPROVE_SIMULATED' THEN 'Straight-through (agent)' "
        "ELSE 'Human review' END AS route, count(*) AS invoices FROM exception_agent.v_latest_assessments a "
        "JOIN gold.fact_invoice f ON f.invoice_id = a.recorded_invoice_id WHERE a.source = 'operational_record' "
        "GROUP BY 1, 2 ORDER BY 1, 2"),
    "ov_findings_by_group": (
        "SELECT f.check_name, count(DISTINCT f.invoice_key) AS invoices, count(*) AS findings "
        "FROM exception_agent.agent_findings f JOIN exception_agent.v_latest_assessments a USING (audit_id) "
        "WHERE f.severity <> 'info' GROUP BY 1 ORDER BY invoices DESC"),
    "ov_open_reviews": "SELECT count(*) AS open_reviews FROM exception_agent.v_open_reviews",
    "ov_departments": ("SELECT department_name, event_count, case_count, employee_event_share, "
                       "median_hours_since_previous_event, p90_hours_since_previous_event "
                       "FROM gold.process_department_summary ORDER BY event_count DESC"),
    # --- process discovery -------------------------------------------------------------------------------
    "pd_summary": "SELECT section, metric, value_numeric, value_text, description FROM gold.process_discovery_summary",
    "pd_variants": ("SELECT variant_id, variant_rank, variant, activity_count, case_count, share_of_cases, "
                    "cumulative_share_of_cases, is_unusual, has_rework, has_exception, median_throughput_hours, "
                    "p90_throughput_hours, example_case_id FROM gold.process_variants ORDER BY variant_rank"),
    "pd_activity": ("SELECT activity, event_count, case_count, share_of_cases, repeat_event_count, "
                    "employee_event_count, system_event_count, median_hours_since_previous_event "
                    "FROM gold.process_activity_statistics ORDER BY event_count DESC"),
    "pd_transitions": ("SELECT from_activity, to_activity, transition_count, case_count, median_hours, p90_hours "
                       "FROM gold.process_transitions ORDER BY transition_count DESC"),
    "pd_waiting_summary": ("SELECT segment, start_activity, end_activity, cases_observed, cases_missing_end, "
                           "median_elapsed_hours, p90_elapsed_hours, threshold_hours, share_over_threshold, measure "
                           "FROM gold.process_waiting_time_summary ORDER BY median_elapsed_hours DESC"),
    "pd_waiting": ("SELECT segment, case_id, elapsed_hours FROM gold.process_waiting_times WHERE is_observed"),
    "pd_bottlenecks": ("SELECT bottleneck_rank, scope, item, affected_cases, observations, median_hours, p90_hours, "
                       "share_over_threshold, threshold_hours, is_bottleneck, term_driven_wait "
                       "FROM gold.process_bottlenecks ORDER BY is_bottleneck DESC, bottleneck_rank NULLS LAST, "
                       "median_hours DESC"),
    "pd_rework": ("SELECT activity, rework_category, case_count, cases_with_rework, rework_event_count, "
                  "share_of_activity_cases FROM gold.process_rework_analysis ORDER BY cases_with_rework DESC"),
    "pd_rework_loops": ("SELECT loop_type, from_activity, to_activity, loop_count, case_count, median_hours "
                        "FROM gold.process_rework_loops ORDER BY loop_count DESC"),
    "pd_deviation_summary": ("SELECT deviation_type, indicator_class, occurrences, case_count, share_of_cases "
                             "FROM gold.process_deviation_summary ORDER BY occurrences DESC"),
    "pd_deviations": ("SELECT case_id, deviation_type, indicator_class, event_timestamp, detail "
                      "FROM gold.process_deviations ORDER BY event_timestamp"),
    "pd_department": ("SELECT activity, department_name, performer_type, event_count, case_count, "
                      "median_hours_since_previous_event FROM gold.process_activity_department"),
    "pd_cases": ("SELECT case_id, invoice_id, supplier_id, variant_id, event_count, has_rework, has_exception, "
                 "exception_categories, first_event_at, last_event_at, throughput_hours, observed_case_status "
                 "FROM gold.process_cases ORDER BY case_id"),
    "pd_case_events": ("SELECT case_event_sequence, event_timestamp, activity, department_name, performer_type, "
                       "outcome, exception_category, source_type, extraction_method, hours_since_previous_event "
                       "FROM gold.process_event_log WHERE case_id = $case_id ORDER BY case_event_sequence"),
    "pd_mining_log": ("SELECT event_id, case_id, supplier_id, activity, event_timestamp, department_id, performer_type, "
                      "source_type, extraction_method, source_priority, include_in_mining "
                      "FROM discovery.event_log WHERE include_in_mining"),
    "pd_suppliers": "SELECT supplier_id, supplier_name FROM gold.dim_supplier ORDER BY supplier_name",
    # --- automation opportunities ------------------------------------------------------------------------
    "au_backlog": "SELECT * FROM gold.automation_backlog ORDER BY priority_rank",
    "au_scores": ("SELECT opportunity_id, opportunity_name, dimension, raw_value, unit, evidence_type, is_measured, "
                  "evidence_note, normalized_score, applied_score, imputed, effective_weight_pct, "
                  "weighted_contribution FROM gold.automation_opportunity_scores ORDER BY opportunity_id, "
                  "dimension_order"),
    "au_scenarios": ("SELECT opportunity_id, opportunity_name, scenario, scenario_order, annual_hours_saved, "
                     "annual_gross_benefit, annual_recurring_cost, net_annual_benefit, implementation_cost, roi_pct, "
                     "payback_months, payback_status, break_even_monthly_volume FROM gold.automation_scenario_analysis "
                     "ORDER BY opportunity_id, scenario_order"),
    "au_feasibility": "SELECT * FROM gold.automation_feasibility_assessment ORDER BY opportunity_id",
    "au_assumptions": ("SELECT category, opportunity_id, parameter, value_numeric, value_text, unit, evidence_type, "
                       "basis FROM gold.automation_scoring_assumptions ORDER BY category, opportunity_id, parameter"),
    "au_portfolio": "SELECT * FROM gold.automation_portfolio_summary ORDER BY scenario_order",
    "au_catalogue": ("SELECT opportunity_id, opportunity_name, description, automation_approach, implemented_in_stage, "
                     "automation_feasibility, feasibility_confidence, implementation_complexity, implementation_cost, "
                     "annual_recurring_cost, assumption_notes FROM prioritization.opportunity_catalogue "
                     "ORDER BY opportunity_id"),
    # --- invoice intelligence ----------------------------------------------------------------------------
    "ii_invoices": ("SELECT invoice_id, invoice_number, supplier_id, supplier_name, invoice_date, due_date, "
                    "gross_amount, currency, invoice_format, channel, processing_status, approval_status, "
                    "payment_status, hold_reason, po_reference FROM gold.fact_invoice ORDER BY invoice_date DESC, "
                    "invoice_id DESC"),
    "ii_documents": ("SELECT document_id, filename, detected_format, profile, extraction_method, processing_status, "
                     "confidence_score, confidence_label, required_fields_present, validation_errors, "
                     "validation_warnings, discrepancies, invoice_number, invoice_date, gross_amount, currency, "
                     "supplier_name, ocr_attempted, processing_timestamp FROM document_intelligence.doc_documents "
                     "ORDER BY filename"),
    # --- exception agent ---------------------------------------------------------------------------------
    "ag_assessments": ("SELECT a.audit_id, a.recorded_invoice_id AS invoice_id, a.invoice_number, a.supplier_id, "
                       "a.supplier_name, a.gross_amount, a.currency, a.risk_score, a.risk_band, a.decision, "
                       "a.decision_rule, a.requires_human_review, a.review_priority, a.finding_count, "
                       "a.critical_finding_count, a.processed_at, a.run_id FROM exception_agent.v_latest_assessments a "
                       "WHERE a.source = 'operational_record' ORDER BY a.risk_score DESC, a.recorded_invoice_id"),
    "ag_rule_summary": ("SELECT rule, check_name, severity, risk_points, blocks_approval, findings, invoices "
                        "FROM exception_agent.v_rule_summary ORDER BY invoices DESC"),
    "ag_iban_invoices": (
        "SELECT count(DISTINCT f.invoice_key) AS invoices FROM exception_agent.agent_findings f "
        "JOIN exception_agent.v_latest_assessments a USING (audit_id) WHERE a.source = 'operational_record' "
        "AND (f.rule LIKE '%IBAN%' OR f.rule = 'SUPPLIER_BANK_DETAILS_CHANGED')"),
    "ag_match_summary": "SELECT match_type, status, invoices FROM exception_agent.v_match_summary",
    "ag_open_reviews": ("SELECT audit_id, invoice_key, agent_decision, priority, risk_score, supplier_name, "
                        "invoice_number, critical_finding_count, queued_at FROM exception_agent.v_open_reviews "
                        "ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, risk_score DESC"),
    "ag_assessment": ("SELECT * FROM exception_agent.agent_assessments WHERE audit_id = $audit_id"),
    "ag_history": ("SELECT audit_id, run_id, processed_at, decision, risk_score, finding_count FROM "
                   "exception_agent.agent_assessments WHERE invoice_key = $invoice_key ORDER BY processed_at DESC"),
    "ag_findings": ("SELECT finding_id, rule, check_name, title, severity, expected_value, observed_value, explanation, "
                    "evidence_json, recommended_action, risk_points, blocks_approval, critical_control "
                    "FROM exception_agent.agent_findings WHERE audit_id = $audit_id "
                    "ORDER BY critical_control DESC, risk_points DESC, rule"),
    "ag_contributions": ("SELECT rule, points, severity, reason FROM exception_agent.agent_risk_contributions "
                         "WHERE audit_id = $audit_id ORDER BY points DESC, rule"),
    "ag_checks": ("SELECT check_name, status, detail FROM exception_agent.agent_checks WHERE audit_id = $audit_id "
                  "ORDER BY check_name"),
    "ag_matches": ("SELECT match_type, status, po_number, gr_ids, matched_amount, invoice_amount, amount_discrepancy, "
                   "missing_records, explanation FROM exception_agent.agent_match_results WHERE audit_id = $audit_id "
                   "ORDER BY match_type"),
    "ag_drafts": ("SELECT draft_id, template, language, recipient_name, subject, body, english_explanation, status, "
                  "editable FROM exception_agent.agent_email_drafts WHERE audit_id = $audit_id ORDER BY template"),
    "ag_review": ("SELECT q.status, q.priority, q.agent_decision, q.final_status, r.reviewer_id, r.reviewed_at, "
                  "r.human_decision, r.is_override, r.override_reason, r.comments FROM exception_agent.agent_review_queue q "
                  "LEFT JOIN exception_agent.agent_reviews r ON r.audit_id = q.audit_id WHERE q.audit_id = $audit_id"),
    "ag_runs": ("SELECT run_id, started_at, finished_at, agent_version, input_mode, llm_mode, invoices_assessed, "
                "approve_simulated, flag_for_review, escalate_to_human, reject_simulated FROM exception_agent.agent_runs "
                "ORDER BY finished_at DESC"),
    # --- data platform -----------------------------------------------------------------------------------
    "dp_tables": ("SELECT table_schema, table_name, table_type FROM information_schema.tables "
                  "ORDER BY table_schema, table_name"),
    "dp_pipeline_runs": ("SELECT execution_id, mode, started_at, finished_at, duration_seconds, status, quality_status "
                         "FROM metadata.pipeline_runs ORDER BY started_at DESC"),
    "dp_quality": ("SELECT layer, check_category, severity, status, count(*) AS checks, sum(affected_count) AS "
                   "affected_records FROM metadata.data_quality_results GROUP BY ALL ORDER BY layer, check_category"),
    "dp_ingestion": ("SELECT dataset, bronze_table, source_format, record_count, expected_record_count, "
                     "checksum_matches_manifest, ingested_at, status FROM metadata.ingestion_log ORDER BY dataset"),
    "dp_company": "SELECT legal_name, city, snapshot_date FROM silver.company LIMIT 1",
}


def _check_params(params: dict[str, Any]) -> dict[str, Any]:
    for k, v in params.items():
        if isinstance(v, str) and not _PARAM_TEXT.match(v):
            raise ValueError(f"invalid parameter {k}")
        if not isinstance(v, str | int | float | date | datetime) and v is not None:
            raise ValueError(f"invalid parameter type for {k}")
    return params


@dataclass
class Warehouse:
    db_path: Path
    protected_dirs: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        self.db_path = Path(self.db_path)
        assert_operational_path(self.db_path, self.protected_dirs)

    @property
    def exists(self) -> bool:
        return self.db_path.exists()

    @property
    def modified(self) -> float:
        return self.db_path.stat().st_mtime if self.exists else 0.0

    @contextmanager
    def connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if not self.exists:
            raise DataUnavailable(f"warehouse not found: {self.db_path.name}")
        con = duckdb.connect(str(self.db_path), read_only=True,
                             config={"enable_external_access": False, "lock_configuration": True})
        try:
            yield con
        finally:
            con.close()

    def query(self, name: str, **params: Any) -> pd.DataFrame:
        sql = QUERIES[name]
        with self.connect() as con:
            try:
                return con.execute(sql, _check_params(params)).df() if params else con.execute(sql).df()
            except duckdb.CatalogException as exc:
                raise DataUnavailable(f"{name}: required table is missing ({str(exc).splitlines()[0][:120]})") from exc

    def try_query(self, name: str, **params: Any) -> pd.DataFrame | None:
        try:
            return self.query(name, **params)
        except DataUnavailable:
            return None

    def has_table(self, qualified: str) -> bool:
        if not self.exists:
            return False
        schema, table = qualified.split(".", 1)
        with self.connect() as con:
            return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND "
                                    "table_name = ?", [schema, table]).fetchone()[0])

    def inventory(self) -> pd.DataFrame:
        """All tables with row counts (identifiers come from DuckDB's catalogue, never from user input)."""
        with self.connect() as con:
            tables = con.execute(QUERIES["dp_tables"]).fetchall()
            rows = []
            for schema, name, kind in tables:
                ident = f'"{schema.replace(chr(34), "")}"."{name.replace(chr(34), "")}"'
                n = con.execute(f"SELECT count(*) FROM {ident}").fetchone()[0]  # noqa: S608 - catalogue identifiers
                rows.append({"schema": schema, "table": name, "type": kind, "rows": n,
                             "approved_for_download": is_approved(f"{schema}.{name}")})
        return pd.DataFrame(rows)

    def preview(self, qualified: str, limit: int = 200) -> pd.DataFrame:
        """Rows of an approved analytical table (downloads use the same check)."""
        if not is_approved(qualified):
            raise PermissionError(f"{qualified} is not an approved analytical dataset")
        schema, table = qualified.split(".", 1)
        with self.connect() as con:
            known = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND "
                                "table_name = ?", [schema, table]).fetchone()[0]
            if not known:
                raise DataUnavailable(f"{qualified} does not exist")
            ident = f'"{schema}"."{table}"'
            limit_sql = "" if limit <= 0 else f" LIMIT {int(limit)}"
            return con.execute(f"SELECT * FROM {ident}{limit_sql}").df()  # noqa: S608 - approved catalogue table


def is_approved(qualified: str) -> bool:
    schema = qualified.split(".", 1)[0]
    return schema in APPROVED_SCHEMAS or qualified in APPROVED_VIEWS
