"""Page 7 — Business Impact: before/after simulation of the same workload (Stage 8 engine).

Measured inputs come from the warehouse; estimates depend on the assumptions in the panel. Changing assumptions and
pressing *Apply* recomputes the results deterministically; *Save simulation run* appends the run to the
``simulation`` schema (historical runs are never overwritten).
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    badge,
    basis_legend,
    empty_state,
    fmt_money,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
    table,
)
from transmutiq.app.services import simulation_service as sim
from transmutiq.app.services.export_service import frame_to_csv_bytes
from transmutiq.app.state import AppContext, clear_caches
from transmutiq.app.views._common import simulation_result
from transmutiq.simulation.config import SimulationConfig
from transmutiq.simulation.store import SimulationStoreError, result_to_dict

KEY = "sim_cfg_json"


def _cfg() -> SimulationConfig:
    if KEY not in st.session_state:
        st.session_state[KEY] = sim.default_config().model_dump_json()
    return SimulationConfig.model_validate_json(st.session_state[KEY])


def _assumption_panel(cfg: SimulationConfig) -> None:
    with st.expander("Simulation assumptions (documented; change and press Apply to recalculate)", expanded=False):
        with st.form("sim_form"):
            c1, c2, c3 = st.columns(3)
            with c1:
                st.markdown("**Finance** " + badge("estimated"), unsafe_allow_html=True)
                hourly = st.number_input("Hourly labour cost (EUR)", 0.0, 500.0, cfg.financial.hourly_labour_cost, 1.0)
                realiz = st.slider("Realizable savings factor", 0.0, 1.0, cfg.financial.realizable_savings_factor, 0.05,
                                   help="Share of released capacity that becomes cash savings")
                impl = st.number_input("Implementation cost (EUR)", 0.0, 5_000_000.0, cfg.financial.implementation_cost,
                                       1000.0, help="Default: Σ Stage 4 costs of OPP-01..07")
                rec = st.number_input("Recurring cost per year (EUR)", 0.0, 1_000_000.0,
                                      cfg.financial.annual_recurring_cost, 500.0)
                vol = st.slider("Volume multiplier (hypothetical)", 1.0, 30.0, float(cfg.volume_multiplier), 0.5,
                                help="1.0 = measured volume. Above 1 the results become hypothetical estimates.")
            with c2:
                st.markdown("**Assisted processing** " + badge("estimated"), unsafe_allow_html=True)
                a = cfg.assisted
                rf = st.number_input("Review minutes — flagged", 0.0, 120.0, a.review_minutes_flag, 1.0)
                re = st.number_input("Review minutes — escalated", 0.0, 240.0, a.review_minutes_escalate, 1.0)
                rr = st.number_input("Review minutes — simulated reject", 0.0, 120.0, a.review_minutes_reject, 1.0)
                pv = st.number_input("PDF field check (minutes)", 0.0, 30.0, a.pdf_verification_minutes, 0.5)
                sv = st.number_input("Scan field check (minutes)", 0.0, 30.0, a.scan_verification_minutes, 0.5)
                need = st.toggle("PDF/scan capture always checked by a human", a.pdf_capture_requires_verification)
            with c3:
                st.markdown("**Effects** " + badge("estimated"), unsafe_allow_html=True)
                er = st.slider("Exception effort reduction", 0.0, 1.0, a.exception_effort_reduction, 0.05)
                dr = st.slider("E-mail draft time reduction", 0.0, 1.0, a.draft_time_reduction, 0.05)
                cd = st.slider("Chatbot deflection of status inquiries", 0.0, 1.0, a.chatbot_deflection_share, 0.05)
                ah = st.number_input("Automated processing (elapsed hours)", 0.0, 48.0, a.automated_processing_hours, 0.5)
                rq = st.number_input("Review queue (elapsed hours)", 0.0, 240.0, a.review_queue_hours, 1.0)
            st.caption("Handling minutes per manual unit are inherited from Stage 4 (registration 6, validation 8, PO "
                       "match 5, GR match 4, exception 20, e-mail 12, inquiry 10 min) and can be changed via "
                       "`scripts/run_simulation.py --config`.")
            b1, b2 = st.columns(2)
            apply = b1.form_submit_button("Apply assumptions", type="primary")
            reset = b2.form_submit_button("Reset to Stage 4 defaults")
        if apply:
            new = sim.config_with(cfg, {
                "financial": {"hourly_labour_cost": hourly, "realizable_savings_factor": realiz,
                              "implementation_cost": impl, "annual_recurring_cost": rec},
                "assisted": {"review_minutes_flag": rf, "review_minutes_escalate": re, "review_minutes_reject": rr,
                             "pdf_verification_minutes": pv, "scan_verification_minutes": sv,
                             "pdf_capture_requires_verification": need, "exception_effort_reduction": er,
                             "draft_time_reduction": dr, "chatbot_deflection_share": cd,
                             "automated_processing_hours": ah, "review_queue_hours": rq},
                "volume_multiplier": vol, "name": "custom"})
            st.session_state[KEY] = new.model_dump_json()
            st.rerun()
        if reset:
            st.session_state[KEY] = sim.default_config().model_dump_json()
            st.rerun()


def render(ctx: AppContext) -> None:
    page_header("Business Impact", "Before/after simulation of the same synthetic invoice workload: baseline manual "
                "processing vs TransmutIQ-assisted processing.", eyebrow="Measure",
                meta="Measured inputs · documented assumptions · reproducible")
    cfg = _cfg()
    _assumption_panel(cfg)
    with st.spinner("Simulating the workload…"):
        result = simulation_result(ctx, cfg)
    if result is None:
        empty_state(st.session_state.get("simulation_input_error", "Simulation inputs are unavailable."),
                    "Build the warehouse and run the exception agent first.")
        return
    v = result.value
    is_default = cfg.config_hash() == sim.default_config().config_hash()
    st.caption(f"Configuration {'Stage 4 defaults' if is_default else 'custom'} · hash {cfg.config_hash()} · dataset "
               f"fingerprint {result.dataset_fingerprint} · {result.invoice_population} invoices over "
               f"{result.months_observed} months · agent run {result.agent_run_id}"
               + (f" · volume ×{cfg.volume_multiplier:g} (hypothetical)" if cfg.volume_multiplier != 1 else ""))
    basis_legend()
    st.write("")
    kpi_row([
        {"label": "Automation rate", "value": f"{v('automation_rate_baseline'):.1f}% → {v('automation_rate_assisted'):.1f}%",
         "basis": "derived", "tone": "good", "note": f"agent straight-through {v('agent_straight_through_rate'):.1f}%"},
        {"label": "Hours saved / year", "value": fmt_number(v("hours_saved_annual")), "basis": "estimated", "tone": "good",
         "note": f"{fmt_number(v('manual_hours_baseline'))} → {fmt_number(v('manual_hours_assisted'))} h in the period"},
        {"label": "Handling time / invoice", "value": f"{v('avg_handling_minutes_baseline'):.1f} → "
         f"{v('avg_handling_minutes_assisted'):.1f} min", "basis": "estimated",
         "note": f"−{v('handling_time_reduction'):.0f}%"},
        {"label": "Cycle time receipt → posting", "value": f"{v('avg_cycle_hours_baseline') / 24:.1f} → "
         f"{v('avg_cycle_hours_assisted') / 24:.1f} days", "basis": "estimated",
         "note": f"baseline measured · −{v('processing_time_reduction'):.0f}%"},
        {"label": "Human intervention", "value": f"{v('human_intervention_rate_baseline'):.0f}% → "
         f"{v('human_intervention_rate_assisted'):.0f}%", "basis": "derived", "tone": "warn",
         "note": f"{int(v('invoices_reviewed_assisted'))} invoices to agent review"},
    ])
    st.write("")
    kpi_row([
        {"label": "Duplicates detected", "value": str(int(v("duplicates_detected"))), "basis": "measured",
         "note": f"{int(v('duplicates_paid_baseline'))} duplicates were paid in the baseline"},
        {"label": "VAT errors detected", "value": str(int(v("vat_errors_detected"))), "basis": "measured"},
        {"label": "Matching discrepancies", "value": str(int(v("matching_discrepancies_detected"))), "basis": "measured"},
        {"label": "IBAN anomalies", "value": str(int(v("iban_anomalies_detected"))), "basis": "measured", "tone": "bad"},
        {"label": "Processing accuracy", "value": f"{v('processing_accuracy_baseline'):.1f}% → "
         f"{v('processing_accuracy_assisted'):.1f}%", "basis": "derived", "tone": "good",
         "note": "invoices without a downstream payment problem"},
    ])

    tabs = st.tabs(["Manual vs assisted", "Detection & control", "Financial impact", "Metrics & formulas",
                    "Saved runs"])
    with tabs[0]:
        comp = [{"item": c["label"].replace(" (unchanged)", ""), "Baseline (manual)": c["baseline_hours"],
                 "TransmutIQ-assisted": c["assisted_hours"]} for c in result.components]
        charts.show(charts.before_after(comp, title="Manual hours by work component (observed period)", unit="Hours",
                                        height=400))
        monthly = pd.DataFrame(result.monthly)
        if not monthly.empty:
            m = monthly.melt(id_vars="month", value_vars=["baseline_hours", "assisted_hours"], var_name="scenario",
                             value_name="hours")
            m["scenario"] = m.scenario.map({"baseline_hours": "Baseline (manual)",
                                            "assisted_hours": "TransmutIQ-assisted"})
            charts.show(charts.line(m, "month", "hours", color="scenario", color_map=theme.SCENARIO_COLORS,
                                    title="Invoice-linked manual hours per month", labels={"month": "",
                                                                                         "hours": "Hours"}))
        inv = pd.DataFrame(result.invoice_results)
        if not inv.empty:
            by = inv.groupby(["invoice_format", "decision"], as_index=False).agg(
                invoices=("invoice_id", "count"), baseline_min=("baseline_minutes", "mean"),
                assisted_min=("assisted_minutes", "mean"))
            section("By capture route and agent decision", "Average manual minutes per invoice.")
            table(by)
    with tabs[1]:
        det = pd.DataFrame([
            {"control": "Duplicate invoices", "invoices": v("duplicates_detected")},
            {"control": "VAT errors", "invoices": v("vat_errors_detected")},
            {"control": "PO / goods-receipt discrepancies", "invoices": v("matching_discrepancies_detected")},
            {"control": "IBAN / bank-detail anomalies", "invoices": v("iban_anomalies_detected")},
            {"control": "Escalated to a human", "invoices": v("exceptions_escalated")}])
        charts.show(charts.bar(det, "invoices", "control", orientation="h", title="Exceptions identified by the agent "
                               "(measured, Stage 6)", labels={"invoices": "Invoices", "control": ""}))
        st.markdown(f"Baseline: AP recorded exceptions on **{int(v('exceptions_recorded_baseline'))}** invoices and "
                    f"**{int(v('duplicates_paid_baseline'))}** duplicate invoices were paid. With the agent, "
                    f"downstream payment problems stopped before payment raise accuracy from "
                    f"**{v('processing_accuracy_baseline'):.1f}%** to **{v('processing_accuracy_assisted'):.1f}%** "
                    "(problems on approved invoices remain).")
        st.caption("Detected exceptions are not treated as prevented losses. Payment-history findings (which look at "
                   "payments made after the invoice) are excluded from the accuracy calculation.")
    with tabs[2]:
        _financial_tab(ctx, cfg, result)
    with tabs[3]:
        mf = sim.metrics_frame(result)
        table(mf, height=520)
        c1, c2 = st.columns(2)
        c1.download_button("Download metrics (CSV)", frame_to_csv_bytes(mf), f"{result.simulation_id}_metrics.csv",
                           "text/csv", key="sim_dl_csv")
        c2.download_button("Download full report (JSON)", json.dumps(result_to_dict(result), indent=2,
                                                                     ensure_ascii=False, default=str).encode("utf-8"),
                           f"{result.simulation_id}.json", "application/json", key="sim_dl_json")
        for note in result.notes:
            st.info(note)
    with tabs[4]:
        _saved_runs(ctx, result)
    footer()


def _financial_tab(ctx: AppContext, cfg: SimulationConfig, result) -> None:  # type: ignore[no-untyped-def]
    v = result.value
    cur = cfg.financial.currency
    kpi_row([
        {"label": "Released capacity value / year", "value": fmt_money(v("capacity_value_annual"), cur),
         "basis": "estimated", "note": "capacity, not cash"},
        {"label": "Realizable savings / year", "value": fmt_money(v("realizable_savings_annual"), cur),
         "basis": "estimated", "note": f"× {cfg.financial.realizable_savings_factor:.0%} realizable"},
        {"label": "Net annual benefit", "value": fmt_money(v("net_annual_benefit"), cur), "basis": "estimated",
         "tone": "good" if v("net_annual_benefit") > 0 else "bad", "note": "after recurring cost"},
        {"label": "ROI (first year / 3 years)", "value": f"{v('roi_year1'):.0f}% / {v('roi_3_years'):.0f}%"
         if v("roi_year1") is not None else "—", "basis": "estimated",
         "tone": "good" if (v("roi_year1") or -1) > 0 else "bad"},
        {"label": "Payback", "value": fmt_number(v("payback_months"), 1, "months") if v("payback_months") else "none",
         "basis": "estimated", "note": f"break-even ≈ {fmt_number(v('break_even_invoices_per_month'))} invoices/month"
         if v("break_even_invoices_per_month") else ""},
    ])
    charts.show(charts.waterfall([("Capacity value", v("capacity_value_annual")),
                                  ("Not realizable", v("realizable_savings_annual") - v("capacity_value_annual")),
                                  ("Recurring cost", -v("annual_recurring_cost")),
                                  ("Net annual benefit", v("net_annual_benefit"))],
                                 title="From released capacity to net annual benefit (estimates)", unit=cur))
    st.markdown(f"{badge('estimated')} Potential cost avoidance (duplicates the agent flags before payment that were "
                f"paid in the baseline): **{fmt_money(v('potential_cost_avoidance'), cur)} per year** — shown "
                "separately and **not** included in savings or ROI, because an avoided payment is not demonstrated.",
                unsafe_allow_html=True)
    section("Volume sensitivity (hypothetical)", "Net annual benefit if the same process handled more invoices.")
    rows = []
    for mult in (1, 2, 5, 10, 15, 20, 30):
        r = simulation_result(ctx, sim.config_with(cfg, {"volume_multiplier": float(mult)}))
        if r is not None:
            rows.append({"invoices_per_month": r.value("invoices_per_month"),
                         "net_annual_benefit": r.value("net_annual_benefit")})
    sens = pd.DataFrame(rows)
    fig = charts.line(sens, "invoices_per_month", "net_annual_benefit", title="Net annual benefit vs monthly volume",
                      labels={"invoices_per_month": "Invoices per month", "net_annual_benefit": f"{cur} per year"})
    if fig is not None:
        fig.add_hline(y=0, line_dash="dot", line_color=theme.GREY)
    charts.show(fig)


def _saved_runs(ctx: AppContext, result) -> None:  # type: ignore[no-untyped-def]
    st.write("Saving appends this configuration and its results to the `simulation` schema and "
             "`exports/simulation/`. Earlier runs are never overwritten.")
    name = st.text_input("Run name", value=result.config.name, key=f"sim_run_name_{result.config.config_hash()}",
                         max_chars=60)
    if st.button("Save simulation run", type="primary", key="sim_save"):
        try:
            to_save = sim.compute(sim.inputs(ctx.db_path, ctx.settings),
                                  sim.config_with(result.config, {"name": name or "custom"}))
            path = sim.save(ctx.db_path, to_save, ctx.settings)
            clear_caches()
            st.success(f"Saved {to_save.simulation_id} (metrics signature {to_save.metrics_signature()}). "
                       f"Export: {path.name if path else '—'}")
        except (SimulationStoreError, OSError) as exc:
            st.error(f"Could not save: {exc}")
        except Exception as exc:  # noqa: BLE001 - e.g. database locked by another process
            st.error(f"Could not save ({type(exc).__name__}). Close other programs writing to the database and retry.")
    runs = sim.runs(ctx.db_path)
    if runs.empty:
        st.caption("No saved runs yet.")
        return
    table(runs)
    pick = st.selectbox("Compare a saved run with the current results", runs.simulation_id, key="sim_compare")
    saved = sim.run_metrics(ctx.db_path, pick)
    cur = sim.metrics_frame(result)[["metric_key", "scenario", "value"]].rename(columns={"value": "current"})
    cmp_ = saved.merge(cur, on=["metric_key", "scenario"], how="left").rename(columns={"value": "saved"})
    cmp_["identical"] = cmp_.apply(lambda r: (pd.isna(r.saved) and pd.isna(r.current)) or r.saved == r.current, axis=1)
    st.caption(f"{int(cmp_.identical.sum())} of {len(cmp_)} metrics identical to the current configuration.")
    table(cmp_[["label", "scenario", "saved", "current", "unit", "basis", "identical"]], height=360)
