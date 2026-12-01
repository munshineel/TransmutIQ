"""Stage 8: before/after simulation engine — formulas, edge cases, reproducibility, persistence, CLI."""

from __future__ import annotations

import json
from datetime import date, datetime

import duckdb
import pytest
from pydantic import ValidationError

from tests.stage8_support import copy_full
from transmutiq.simulation.cli import main as sim_main
from transmutiq.simulation.config import DEFAULT_IN_SCOPE, SimulationConfig, default_config
from transmutiq.simulation.engine import run_simulation, simulate_invoice
from transmutiq.simulation.inputs import SimulationInputError, SimulationInputs, load_inputs
from transmutiq.simulation.store import SimulationStoreError, list_runs, save_simulation

T0 = datetime(2026, 7, 1, 9, 0, 0)


def invoice(**kw):  # type: ignore[no-untyped-def]
    base = {"invoice_id": "INV-000001", "supplier_id": "SUP-0001", "invoice_format": "pdf", "currency": "EUR",
            "gross_amount": 1000, "invoice_date": date(2026, 1, 5), "is_paid": True, "duplicate_of_invoice_id": None,
            "has_exception": False, "registrations": 1, "supplier_lookups": 1, "validations": 1, "po_matches": 1,
            "gr_matches": 1, "exception_events": 0, "exceptions_recorded": 0, "correspondence_emails": 0,
            "status_inquiries": 0, "payment_returned": False, "payment_amount_differs": False,
            "payment_reference_reused": False, "audit_id": "AUD-1", "decision": "APPROVE_SIMULATED", "risk_score": 0,
            "dup_finding": False, "vat_finding": False, "matching_finding": False, "iban_finding": False,
            "prepayment_block": False, "drafts": 0, "receipt_to_registration_hours": 10.0,
            "registration_to_validation_hours": 20.0, "validation_to_approval_hours": None,
            "approval_to_posting_hours": None, "validation_to_posting_hours": 30.0, "posting_to_payment_hours": 100.0,
            "receipt_to_payment_hours": 160.0}
    return {**base, **kw}


def inputs(invoices, months=1, **kw):  # type: ignore[no-untyped-def]
    return SimulationInputs(invoices=invoices, months_observed=months, unlinked_inquiries=kw.get("unlinked_inquiries", 0),
                            unlinked_correspondence=kw.get("unlinked_correspondence", 0),
                            approval_admin_items=kw.get("approval_admin_items", 0), snapshot_date=date(2026, 6, 30),
                            agent_run_id="RUN-X", source="test")


# --- configuration ------------------------------------------------------------------------------------------
def test_defaults_come_from_the_stage4_catalogue() -> None:
    from transmutiq.prioritization.catalogue import default_config as s4

    cfg, stage4 = default_config(), s4()
    pools = {p.pool_id: p.minutes_per_unit for p in stage4.pools}
    assert cfg.minutes.validation == pools["P_VALIDATION"] and cfg.minutes.registration == pools["P_REGISTRATION"]
    assert cfg.financial.hourly_labour_cost == stage4.financial.hourly_labour_cost
    in_scope = [o for o in stage4.opportunities if o.opportunity_id in DEFAULT_IN_SCOPE]
    assert cfg.financial.implementation_cost == sum(o.implementation_cost_eur for o in in_scope)
    assert "OPP-08" not in cfg.financial.in_scope_opportunities


def test_configuration_is_validated() -> None:
    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"assisted": {"chatbot_deflection_share": 1.5}})
    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"financial": {"hourly_labour_cost": -1}})
    with pytest.raises(ValidationError):
        SimulationConfig(volume_multiplier=0)
    assert default_config().config_hash() == default_config().config_hash()
    assert SimulationConfig(name="other").config_hash() == SimulationConfig().config_hash()  # name not in hash


# --- per-invoice formulas -----------------------------------------------------------------------------------
def test_baseline_minutes_are_units_times_minutes() -> None:
    cfg = SimulationConfig()
    r = simulate_invoice(invoice(validations=2, exception_events=1, correspondence_emails=2, status_inquiries=1), cfg)
    m = cfg.minutes
    assert r["baseline_capture_minutes"] == m.registration + m.supplier_identification
    assert r["baseline_validation_matching_minutes"] == 2 * m.validation + m.po_matching + m.gr_matching
    assert r["baseline_exceptions_minutes"] == m.exception_handling
    assert r["baseline_supplier_correspondence_minutes"] == 2 * m.supplier_correspondence
    assert r["baseline_status_inquiries_minutes"] == m.status_inquiry


def test_assisted_capture_depends_on_format_and_review_on_decision() -> None:
    cfg = SimulationConfig()
    a = cfg.assisted
    assert simulate_invoice(invoice(invoice_format="xrechnung_xml"), cfg)["assisted_capture_minutes"] == 0
    assert simulate_invoice(invoice(invoice_format="pdf"), cfg)["assisted_capture_minutes"] == a.pdf_verification_minutes
    assert simulate_invoice(invoice(invoice_format="scanned_pdf"), cfg)["assisted_capture_minutes"] == \
        a.scan_verification_minutes
    for dec, minutes in (("APPROVE_SIMULATED", 0), ("FLAG_FOR_REVIEW", a.review_minutes_flag),
                         ("ESCALATE_TO_HUMAN", a.review_minutes_escalate), ("REJECT_SIMULATED", a.review_minutes_reject),
                         (None, a.review_minutes_flag)):
        assert simulate_invoice(invoice(decision=dec), cfg)["assisted_validation_matching_minutes"] == minutes


def test_touchless_requires_approval_structured_capture_and_no_exceptions() -> None:
    cfg = SimulationConfig()
    assert simulate_invoice(invoice(invoice_format="zugferd_pdf"), cfg)["touchless_assisted"]
    assert not simulate_invoice(invoice(invoice_format="pdf"), cfg)["touchless_assisted"]
    assert not simulate_invoice(invoice(invoice_format="zugferd_pdf", decision="FLAG_FOR_REVIEW"), cfg)["touchless_assisted"]
    assert not simulate_invoice(invoice(invoice_format="zugferd_pdf", exception_events=1), cfg)["touchless_assisted"]
    relaxed = SimulationConfig(assisted={"pdf_capture_requires_verification": False})
    assert simulate_invoice(invoice(invoice_format="pdf"), relaxed)["touchless_assisted"]
    assert not simulate_invoice(invoice(), cfg)["touchless_baseline"]
    assert simulate_invoice(invoice(registrations=0, supplier_lookups=0, validations=0, po_matches=0, gr_matches=0),
                            cfg)["touchless_baseline"]


def test_drafts_chatbot_and_exception_effects() -> None:
    cfg = SimulationConfig()
    a = cfg.assisted
    r = simulate_invoice(invoice(correspondence_emails=2, drafts=1, exception_events=2, status_inquiries=2), cfg)
    assert r["assisted_supplier_correspondence_minutes"] == pytest.approx(
        2 * cfg.minutes.supplier_correspondence * (1 - a.draft_time_reduction))
    assert r["assisted_exceptions_minutes"] == pytest.approx(2 * cfg.minutes.exception_handling *
                                                             (1 - a.exception_effort_reduction))
    assert r["assisted_status_inquiries_minutes"] == pytest.approx(2 * cfg.minutes.status_inquiry *
                                                                   (1 - a.chatbot_deflection_share))
    no_draft = simulate_invoice(invoice(correspondence_emails=2, drafts=0), cfg)
    assert no_draft["assisted_supplier_correspondence_minutes"] == 2 * cfg.minutes.supplier_correspondence


def test_cycle_time_keeps_approvals_and_handles_missing_timestamps() -> None:
    cfg = SimulationConfig()
    r = simulate_invoice(invoice(), cfg)
    assert r["baseline_cycle_hours"] == 60.0
    assert r["assisted_cycle_hours"] == cfg.assisted.automated_processing_hours + 30.0
    rev = simulate_invoice(invoice(decision="FLAG_FOR_REVIEW"), cfg)
    assert rev["assisted_cycle_hours"] == cfg.assisted.automated_processing_hours + cfg.assisted.review_queue_hours + 30
    missing = simulate_invoice(invoice(validation_to_posting_hours=None), cfg)
    assert missing["baseline_cycle_hours"] is None and missing["assisted_cycle_hours"] is None


def test_problem_prevention_needs_a_prepayment_block() -> None:
    cfg = SimulationConfig()
    dup = invoice(duplicate_of_invoice_id="INV-000000", is_paid=True, decision="REJECT_SIMULATED", prepayment_block=True)
    assert simulate_invoice(dup, cfg)["problem_stopped_before_payment"]
    approved = invoice(payment_returned=True)
    assert simulate_invoice(approved, cfg)["downstream_problem"]
    assert not simulate_invoice(approved, cfg)["problem_stopped_before_payment"]
    payment_only = invoice(payment_amount_differs=True, decision="FLAG_FOR_REVIEW", prepayment_block=False)
    assert not simulate_invoice(payment_only, cfg)["problem_stopped_before_payment"]


# --- aggregate metrics --------------------------------------------------------------------------------------
def test_aggregate_formulas() -> None:
    cfg = SimulationConfig(financial={"implementation_cost": 1000.0, "annual_recurring_cost": 100.0,
                                      "hourly_labour_cost": 60.0, "realizable_savings_factor": 0.5})
    invs = [invoice(invoice_id=f"INV-{i:06d}", invoice_format="xrechnung_xml") for i in range(1, 4)] + \
        [invoice(invoice_id="INV-000004", decision="ESCALATE_TO_HUMAN")]
    r = run_simulation(inputs(invs, months=6), cfg, executed_at=T0)
    base_h, ass_h = r.value("manual_hours_baseline"), r.value("manual_hours_assisted")
    assert r.value("hours_saved") == pytest.approx(base_h - ass_h, abs=0.01)
    assert r.value("hours_saved_annual") == pytest.approx((base_h - ass_h) * 2, abs=0.02)
    assert r.value("automation_rate_assisted") == 75.0 and r.value("human_intervention_rate_assisted") == 25.0
    assert r.value("agent_straight_through_rate") == 75.0 and r.value("exceptions_escalated") == 1
    realizable = r.value("hours_saved_annual") * 60 * 0.5
    assert r.value("realizable_savings_annual") == pytest.approx(realizable, abs=0.05)
    net = r.value("realizable_savings_annual") - 100
    assert r.value("net_annual_benefit") == pytest.approx(net, abs=0.05)
    assert r.value("roi_year1") == pytest.approx((r.value("realizable_savings_annual") - 100 - 1000) / 1000 * 100, abs=0.05)
    if net > 0:
        assert r.value("payback_months") == pytest.approx(1000 / (net / 12), abs=0.1)
    hb, ha = r.value("avg_cycle_hours_baseline"), r.value("avg_cycle_hours_assisted")
    assert r.value("processing_time_reduction") == pytest.approx((hb - ha) / hb * 100, abs=0.01)


def test_negative_benefit_has_no_payback_and_break_even_volume() -> None:
    cfg = SimulationConfig(financial={"implementation_cost": 100000.0, "annual_recurring_cost": 50000.0})
    r = run_simulation(inputs([invoice()], months=12), cfg, executed_at=T0)
    assert r.value("net_annual_benefit") < 0 and r.value("payback_months") is None
    assert r.value("roi_year1") < 0 and r.value("break_even_invoices_per_month") > 1
    assert any("do not repay" in n for n in r.notes)


def test_zero_implementation_cost_and_zero_volume() -> None:
    free = run_simulation(inputs([invoice()], months=1), SimulationConfig(
        financial={"implementation_cost": 0.0, "annual_recurring_cost": 0.0}), executed_at=T0)
    assert free.value("roi_year1") is None and free.value("payback_months") == 0.0
    empty = run_simulation(inputs([], months=0), SimulationConfig(), executed_at=T0)
    assert empty.value("total_invoices") == 0 and empty.value("automation_rate_assisted") is None
    assert empty.value("hours_saved_annual") == 0 and empty.value("payback_months") is None
    assert empty.value("break_even_invoices_per_month") is None


def test_capacity_savings_and_avoidance_are_separate() -> None:
    dup = invoice(invoice_id="INV-000002", duplicate_of_invoice_id="INV-000001", is_paid=True, dup_finding=True,
                  gross_amount=5000, decision="REJECT_SIMULATED", prepayment_block=True)
    r = run_simulation(inputs([invoice(), dup], months=12), SimulationConfig(), executed_at=T0)
    assert r.value("potential_cost_avoidance") == 5000.0
    assert r.value("realizable_savings_annual") == pytest.approx(
        r.value("capacity_value_annual") * SimulationConfig().financial.realizable_savings_factor, abs=0.01)
    assert r.value("realizable_savings_annual") < 5000  # the duplicate value is not counted as savings


def test_no_double_counting_components_sum_to_totals() -> None:
    invs = [invoice(invoice_id=f"INV-{i:06d}", exception_events=i % 2, correspondence_emails=i % 3, drafts=i % 2,
                    status_inquiries=1) for i in range(1, 30)]
    r = run_simulation(inputs(invs, months=3, unlinked_inquiries=4, unlinked_correspondence=2,
                              approval_admin_items=3), SimulationConfig(), executed_at=T0)
    assert sum(c["baseline_hours"] for c in r.components) == pytest.approx(r.value("manual_hours_baseline"), abs=0.02)
    assert sum(c["assisted_hours"] for c in r.components) == pytest.approx(r.value("manual_hours_assisted"), abs=0.02)
    per_invoice = sum(x["baseline_minutes"] for x in r.invoice_results) / 60
    global_h = (4 * 10 + 2 * 12 + 3 * 10) / 60
    assert per_invoice + global_h == pytest.approx(r.value("manual_hours_baseline"), abs=0.05)
    approval = next(c for c in r.components if c["component"] == "approval_admin")
    assert approval["hours_saved"] == 0  # approval administration is not claimed


def test_volume_multiplier_scales_annual_values_only() -> None:
    base = run_simulation(inputs([invoice()], months=12), SimulationConfig(), executed_at=T0)
    big = run_simulation(inputs([invoice()], months=12), SimulationConfig(volume_multiplier=10), executed_at=T0)
    assert big.value("hours_saved_annual") == pytest.approx(10 * base.value("hours_saved_annual"), abs=0.05)
    assert big.value("hours_saved") == base.value("hours_saved")
    assert big.metric("invoices_per_month").basis == "estimated"


def test_every_metric_has_a_basis_and_formula() -> None:
    r = run_simulation(inputs([invoice()], months=1), SimulationConfig(), executed_at=T0)
    assert {m.basis for m in r.metrics} <= {"measured", "estimated", "derived"}
    assert all(m.formula for m in r.metrics)
    required = {"total_invoices", "automation_rate_assisted", "avg_handling_minutes_assisted", "manual_hours_baseline",
                "hours_saved", "processing_time_reduction", "duplicates_detected", "vat_errors_detected",
                "matching_discrepancies_detected", "iban_anomalies_detected", "exceptions_escalated",
                "human_intervention_rate_assisted", "processing_accuracy_assisted", "potential_cost_avoidance",
                "realizable_savings_annual", "roi_year1", "payback_months"}
    assert required <= {m.key for m in r.metrics}


# --- real warehouse -----------------------------------------------------------------------------------------
def test_simulation_on_the_full_warehouse_is_reproducible(full_warehouse) -> None:  # type: ignore[no-untyped-def]
    a = run_simulation(load_inputs(full_warehouse.db_path), default_config(), executed_at=T0)
    b = run_simulation(load_inputs(full_warehouse.db_path), default_config(), executed_at=datetime(2027, 1, 1))
    assert a.metrics_signature() == b.metrics_signature() and a.dataset_fingerprint == b.dataset_fingerprint
    assert a.value("total_invoices") == 720 and a.months_observed == 18
    other = run_simulation(load_inputs(full_warehouse.db_path), SimulationConfig(
        assisted={"chatbot_deflection_share": 0.0}), executed_at=T0)
    assert other.metrics_signature() != a.metrics_signature()


def test_measured_metrics_match_the_agent_tables(full_warehouse) -> None:  # type: ignore[no-untyped-def]
    r = run_simulation(load_inputs(full_warehouse.db_path), default_config(), executed_at=T0)
    with duckdb.connect(str(full_warehouse.db_path), read_only=True) as con:
        approve = con.execute("SELECT count(*) FROM exception_agent.v_latest_assessments WHERE decision = "
                              "'APPROVE_SIMULATED' AND source = 'operational_record'").fetchone()[0]
        dup = con.execute("SELECT count(DISTINCT f.invoice_key) FROM exception_agent.agent_findings f JOIN "
                          "exception_agent.v_latest_assessments a USING (audit_id) WHERE f.check_name = "
                          "'duplicate_detection'").fetchone()[0]
    assert r.value("agent_straight_through_rate") == pytest.approx(approve / 720 * 100, abs=0.01)
    assert r.value("duplicates_detected") == dup
    assert r.value("automation_rate_assisted") <= r.value("agent_straight_through_rate")


def test_missing_stage6_tables_raise_a_clear_error(warehouse) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SimulationInputError, match="exception_agent"):
        load_inputs(warehouse.db_path)


def test_missing_database_raises(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SimulationInputError, match="not found"):
        load_inputs(tmp_path / "none.duckdb")


def test_saving_is_append_only(full_warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    r = run_simulation(load_inputs(db), default_config(), executed_at=T0)
    path = save_simulation(db, r, export_dir=tmp_path / "exports")
    assert path and json.loads(path.read_text(encoding="utf-8"))["metrics_signature"] == r.metrics_signature()
    with pytest.raises(SimulationStoreError, match="never overwritten"):
        save_simulation(db, r)
    r2 = run_simulation(load_inputs(db), default_config(), executed_at=datetime(2026, 7, 1, 10, 0, 0))
    save_simulation(db, r2)
    runs = list_runs(db)
    assert len(runs) == 2 and set(runs.metrics_signature) == {r.metrics_signature()}
    with duckdb.connect(str(db), read_only=True) as con:
        n = con.execute("SELECT count(*) FROM simulation.simulation_invoice_results").fetchone()[0]
        meta = con.execute("SELECT config_json, dataset_fingerprint, methodology_version FROM simulation.simulation_runs "
                           "LIMIT 1").fetchone()
    assert n == 1440 and json.loads(meta[0])["financial"] and meta[1] and meta[2] == "8.0.0"


def test_cli(full_warehouse, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    assert sim_main(["--db-path", str(db), "--no-save"]) == 0
    out = capsys.readouterr().out
    assert "720 invoices" in out and "[measured" in out and "[estimated" in out
    assert sim_main(["--db-path", str(db), "--json", "--output-dir", str(tmp_path / "x")]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["invoice_population"] == 720 and payload["metrics"]
    assert sim_main(["--db-path", str(db), "--list"]) == 0 and "SIM-" in capsys.readouterr().out
    cfg = tmp_path / "cfg.json"
    assert sim_main(["--write-default-config", str(cfg)]) == 0
    bad = tmp_path / "bad.json"
    bad.write_text('{"assisted": {"chatbot_deflection_share": 3}}', encoding="utf-8")
    assert sim_main(["--db-path", str(db), "--config", str(bad), "--no-save"]) == 2
    assert sim_main(["--db-path", str(tmp_path / "none.duckdb"), "--no-save"]) == 3
