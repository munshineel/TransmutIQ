"""Discovery quality checks that need no labels.

* :func:`category_consistency` - compares the extracted communication activity with the
  operational ``category`` of the e-mail / ticket (set by the mailbox / service desk).
  The extractors never see that field, so agreement is an independent plausibility
  check, not an accuracy measure against labels.
* :func:`compare_methods` - activity-level agreement between Groq and the deterministic
  rules on the same records (only in Groq runs).
* :func:`discovery_checks` - technical checks of the Stage 3 Gold tables, including the
  reconciliation of SQL variants/transitions with pm4py's own results.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from transmutiq.config.data_access import EVALUATION_ONLY_TABLES, LABEL_COLUMN_NAMES, LABEL_NAME_FRAGMENTS
from transmutiq.data_platform.database import Database
from transmutiq.discovery.models import ExtractedEvent

#: Operational category -> communication activities consistent with it (empty = no event expected).
EXPECTED_ACTIVITIES: dict[tuple[str, str | None], frozenset[str]] = {
    ("email:invoice_submission", "inbound"): frozenset({"Invoice received"}),
    ("email:approval_reminder", "internal"): frozenset({"Approval reminder sent", "Approval escalated"}),
    ("email:missing_goods_receipt", "internal"): frozenset({"Goods receipt requested", "Goods receipt confirmed"}),
    ("email:duplicate_invoice_notification", "outbound"): frozenset({"Duplicate invoice notified"}),
    ("email:payment_status_enquiry", "inbound"): frozenset({"Payment status requested"}),
    ("email:payment_status_enquiry", "outbound"): frozenset({"Payment status provided"}),
    ("email:overdue_payment_enquiry", "inbound"): frozenset({"Payment reminder received"}),
    ("email:master_data_update", "inbound"): frozenset({"Supplier master data change requested"}),
    ("ticket:e_invoice_import_error", None): frozenset({"E-invoice import error reported"}),
    ("ticket:missing_goods_receipt", None): frozenset({"Goods receipt requested"}),
    ("ticket:approval_workflow", None): frozenset({"Approval delay reported"}),
    ("ticket:payment_returned", None): frozenset({"Payment failure reported"}),
    ("ticket:payment_status", None): frozenset({"Payment reminder received", "Supplier query received",
                                                "Payment status requested"}),
    ("ticket:blocked_invoice", None): frozenset({"Payment status requested"}),
    ("ticket:master_data_change", None): frozenset({"Supplier master data change requested"}),
    ("ticket:vat_question", None): frozenset({"Supplier query received"}),
    ("ticket:access_request", None): frozenset(),
}
for _cat in ("amount_discrepancy", "vat_discrepancy", "bank_details_query", "general_clarification",
             "missing_po_clarification"):
    EXPECTED_ACTIVITIES[(f"email:{_cat}", "outbound")] = frozenset({"Supplier contacted"})
    EXPECTED_ACTIVITIES[(f"email:{_cat}", "inbound")] = frozenset({"Clarification received"})


def load_categories(db: Database) -> dict[str, tuple[str, str | None]]:
    """record id -> (prefixed operational category, direction). Read separately from the extractor input."""
    rows = db.fetchall("SELECT email_id, 'email:' || category, direction FROM silver.emails "
                       "UNION ALL SELECT ticket_id, 'ticket:' || category, NULL FROM silver.support_tickets")
    return {r[0]: (r[1], r[2]) for r in rows}


@dataclass
class ConsistencyResult:
    records: int
    consistent: int
    inconsistent: list[dict[str, Any]]
    by_category: dict[str, dict[str, int]]

    @property
    def rate(self) -> float | None:
        return round(self.consistent / self.records, 4) if self.records else None


def category_consistency(record_ids: list[str], events: list[ExtractedEvent],
                         categories: dict[str, tuple[str, str | None]]) -> ConsistencyResult:
    by_record: dict[str, set[str]] = {}
    for e in events:
        if e.timestamp_quality.value == "source_record":  # the communication's own act
            by_record.setdefault(e.source_record_id, set()).add(e.activity)
    consistent, bad = 0, []
    stats: dict[str, Counter[str]] = {}
    for rid in record_ids:
        cat, direction = categories.get(rid, ("unknown", None))
        expected = EXPECTED_ACTIVITIES.get((cat, direction), EXPECTED_ACTIVITIES.get((cat, None)))
        got = by_record.get(rid, set())
        ok = (not got) if expected is not None and not expected else bool(expected and got & expected)
        key = f"{cat}/{direction}" if direction else cat
        stats.setdefault(key, Counter())["consistent" if ok else "inconsistent"] += 1
        if ok:
            consistent += 1
        else:
            bad.append({"source_record_id": rid, "category": key, "extracted": sorted(got),
                        "expected_any_of": sorted(expected or [])})
    return ConsistencyResult(len(record_ids), consistent, bad, {k: dict(v) for k, v in sorted(stats.items())})


def compare_methods(record_ids: list[str], llm_events: list[ExtractedEvent],
                    rule_events: list[ExtractedEvent]) -> dict[str, Any]:
    """Per record, compare the sets of extracted activities (Groq vs rules)."""
    def sets(events: list[ExtractedEvent]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for e in events:
            out.setdefault(e.source_record_id, set()).add(e.activity)
        return out

    a, b = sets(llm_events), sets(rule_events)
    rows, exact = [], 0
    pairs_both = pairs_llm_only = pairs_rules_only = 0
    for rid in record_ids:
        x, y = a.get(rid, set()), b.get(rid, set())
        exact += x == y
        pairs_both += len(x & y)
        pairs_llm_only += len(x - y)
        pairs_rules_only += len(y - x)
        rows.append({"source_record_id": rid, "groq_activities": "; ".join(sorted(x)),
                     "rule_activities": "; ".join(sorted(y)), "identical": x == y})
    n = len(record_ids)
    return {"records_compared": n, "identical_activity_sets": exact,
            "identical_share": round(exact / n, 4) if n else None,
            "activities_both": pairs_both, "activities_groq_only": pairs_llm_only,
            "activities_rules_only": pairs_rules_only, "rows": rows}


# ---------------------------------------------------------------------------
# Technical checks on the Stage 3 tables
# ---------------------------------------------------------------------------
GRAINS: dict[str, str] = {
    "discovered_events": "event_id",
    "process_event_log": "event_id",
    "process_variants": "variant_id",
    "process_cases": "case_id",
    "process_activity_statistics": "activity",
    "process_activity_monthly": "activity, event_month",
    "process_activity_department": "activity, department_id, performer_type",
    "process_activity_outcomes": "activity, outcome",
    "process_activity_supplier_category": "activity, supplier_category",
    "process_department_summary": "department_id",
    "process_transitions": "from_activity, to_activity",
    "process_waiting_times": "segment, case_id",
    "process_waiting_time_summary": "segment",
    "process_bottlenecks": "scope, item",
    "process_approval_delays": "event_id",
    "process_approval_backlog_monthly": "month_end",
    "process_exception_delays": "exception_category",
    "process_rework_analysis": "activity",
    "process_rework_loops": "loop_type, from_activity, to_activity",
    "process_rework_department": "department_id, rework_category",
    "process_rework_summary": "rework_category",
    "process_deviations": "case_id, deviation_type, coalesce(event_id, '')",
    "process_deviation_summary": "deviation_type",
    "process_discovery_quality": "metric",
    "process_discovery_summary": "section, metric",
}


def discovery_checks(db: Database) -> list[dict[str, Any]]:
    """Run the Stage 3 technical checks; each returns the offending rows (empty = pass)."""
    label_names = ", ".join(f"'{m}'" for m in sorted(LABEL_COLUMN_NAMES | EVALUATION_ONLY_TABLES))
    fragments = " OR ".join(f"lower(table_name) LIKE '%{f}%'" for f in LABEL_NAME_FRAGMENTS)
    checks: list[tuple[str, str, str]] = [
        (f"grain.{t}", f"Exactly one row per {keys} in gold.{t}",
         f"SELECT concat_ws('|', {keys}) FROM gold.{t} GROUP BY {keys} HAVING count(*) > 1")
        for t, keys in GRAINS.items()
    ]
    checks += [
        ("event_log.every_source_event_kept",
         "Every Silver process event is in discovery.event_log (nothing dropped)",
         "SELECT event_id FROM silver.process_events EXCEPT SELECT event_id FROM discovery.event_log"),
        ("event_log.mining_count", "gold.process_event_log has exactly the include_in_mining events",
         "SELECT 'mined=' || (SELECT count(*) FROM gold.process_event_log) WHERE (SELECT count(*) FROM "
         "gold.process_event_log) <> (SELECT count(*) FROM discovery.event_log WHERE include_in_mining)"),
        ("event_log.mined_events_have_case_and_time", "Mined events have a case id and a precise timestamp",
         "SELECT event_id FROM gold.process_event_log WHERE case_id IS NULL OR event_timestamp IS NULL "
         "OR timestamp_quality NOT IN ('recorded', 'source_record', 'explicit_datetime')"),
        ("event_log.no_duplicates_or_rejects_mined", "No rejected or duplicate-candidate event is mined",
         "SELECT event_id FROM gold.process_event_log WHERE validation_status IN ('rejected', 'duplicate_candidate')"),
        ("event_log.extraction_provenance", "Every extracted event names its source record and method",
         "SELECT event_id FROM discovery.event_log WHERE source_type <> 'process_event' AND (source_record_id IS NULL "
         "OR extraction_method NOT IN ('groq_llm', 'deterministic_rules') OR evidence IS NULL)"),
        ("extraction_log.every_record_logged", "Every examined record has exactly one extraction log row",
         "SELECT source_record_id FROM discovery.extraction_log GROUP BY source_type, source_record_id "
         "HAVING count(*) > 1"),
        ("pm4py.variants_reconcile", "SQL variants and case counts equal pm4py.get_variants",
         "SELECT coalesce(v.variant, p.variant) FROM gold.process_variants v FULL OUTER JOIN discovery.pm4py_variants p "
         "ON p.variant = v.variant WHERE v.case_count IS DISTINCT FROM p.case_count"),
        ("pm4py.transitions_reconcile", "SQL transition counts equal the pm4py directly-follows graph",
         "SELECT coalesce(t.from_activity, d.from_activity) || ' -> ' || coalesce(t.to_activity, d.to_activity) "
         "FROM gold.process_transitions t FULL OUTER JOIN discovery.pm4py_dfg d ON d.from_activity = t.from_activity "
         "AND d.to_activity = t.to_activity WHERE t.transition_count IS DISTINCT FROM d.frequency"),
        ("waiting_times.non_negative", "Elapsed hours are never negative",
         "SELECT segment || '|' || case_id FROM gold.process_waiting_times WHERE elapsed_hours < 0"),
        ("cases.reconcile_with_log", "Case count equals distinct cases of the mined log",
         "SELECT 'cases' WHERE (SELECT count(*) FROM gold.process_cases) <> "
         "(SELECT count(DISTINCT case_id) FROM gold.process_event_log)"),
        ("variants.shares_sum_to_one", "Variant shares sum to 1 (rounding tolerance)",
         "SELECT 'sum=' || sum(share_of_cases) FROM gold.process_variants HAVING abs(sum(share_of_cases) - 1) > 0.01"),
        ("no_label_columns", "No discovery or Gold table carries a label column or label-like name",
         "SELECT table_schema || '.' || table_name || '.' || column_name FROM information_schema.columns "
         f"WHERE table_schema IN ('discovery', 'gold') AND lower(column_name) IN ({label_names}) "
         "UNION ALL SELECT table_schema || '.' || table_name FROM information_schema.tables "
         f"WHERE table_schema IN ('discovery', 'gold') AND ({fragments} OR lower(table_name) IN ({label_names}))"),
        ("portable_column_types", "Stage 3 Gold columns use Parquet/Power BI-friendly types",
         "SELECT table_name || '.' || column_name || ' ' || data_type FROM information_schema.columns "
         "WHERE table_schema = 'gold' AND (table_name LIKE 'process_%' OR table_name = 'discovered_events') "
         "AND (data_type IN ('HUGEINT', 'UHUGEINT', 'INTERVAL') "
         "OR data_type LIKE '%[]' OR data_type LIKE 'STRUCT%' OR data_type LIKE 'MAP%')"),
    ]
    results = []
    for check_id, description, sql in checks:
        try:
            rows = [str(r[0]) for r in db.fetchall(sql)]
            status = "pass" if not rows else "fail"
            error = None
        except Exception as exc:  # noqa: BLE001 - a broken check is a failure, reported
            rows, status, error = [], "error", f"{type(exc).__name__}: {exc}"
        results.append({"check_id": check_id, "description": description, "status": status,
                        "affected_count": len(rows), "affected_examples": rows[:10], "error": error})
    return results
