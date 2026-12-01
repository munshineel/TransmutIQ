"""Page 1 — Executive Overview: the AP transformation at a glance (measured facts vs simulation estimates)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    basis_legend,
    empty_state,
    fmt_money,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
)
from transmutiq.app.state import AppContext, q
from transmutiq.app.views._common import default_simulation

CHECK_LABELS = {"supplier_verification": "Supplier verification", "invoice_validation": "Financial validation",
                "duplicate_detection": "Duplicate detection", "purchase_order_matching": "PO matching",
                "goods_receipt_matching": "Goods-receipt matching", "payment_controls": "Payment controls",
                "anomaly_detection": "Anomaly indicators"}


def management_summary(facts: dict) -> str:
    """Plain-language summary built only from the metrics passed in."""
    parts = [f"NordWerk's accounts payable processed **{facts['invoices']:,} invoices** from "
             f"**{facts['suppliers']} suppliers** over {facts['months']} months"
             + (f" (EUR {facts['eur_value']:,.0f} gross in EUR invoices)." if facts.get("eur_value") else ".")]
    if facts.get("cycle_median_days") is not None:
        parts.append(f"The observed median time from receipt to payment is **{facts['cycle_median_days']:.1f} days**.")
    if facts.get("straight_through") is not None:
        parts.append(f"The exception agent recommended **{facts['straight_through']:.0f}%** of invoices for "
                     f"straight-through processing (simulated) and routed **{facts['reviewed']:,}** to human review, "
                     f"of which **{facts['open_reviews']:,}** are still open.")
    if facts.get("hours_saved_annual") is not None:
        parts.append(
            f"The before/after simulation estimates **{facts['hours_saved_annual']:,.0f} hours per year** of manual "
            f"work removed (automation rate {facts['automation_baseline']:.0f}% → {facts['automation_assisted']:.0f}%), "
            f"worth about EUR {facts['realizable']:,.0f} per year in realizable savings under the documented "
            "assumptions.")
        if facts.get("roi") is not None and facts["roi"] < 0:
            parts.append(f"At this volume the savings do **not** repay the estimated implementation cost (first-year "
                         f"ROI {facts['roi']:.0f}%); payback within the horizon would need about "
                         f"{facts['break_even']:,.0f} invoices per month. The case rests on control quality (duplicates, "
                         "bank-detail and VAT checks) more than on labour savings.")
    return " ".join(parts)


def render(ctx: AppContext) -> None:
    page_header("Executive Overview", "How NordWerk's accounts payable operates today and what TransmutIQ changes.",
                eyebrow="Overview", meta="Fictional NordWerk GmbH · synthetic data")
    counts = q(ctx, "ov_counts")
    if counts is None:
        empty_state("Core invoice tables are missing.", "Run `python scripts/run_data_pipeline.py --full-refresh`.")
        return
    c = counts.iloc[0]
    value = q(ctx, "ov_value_by_currency")
    cycle = q(ctx, "ov_cycle")
    decisions = q(ctx, "ov_decisions")
    open_rev = q(ctx, "ov_open_reviews")
    findings = q(ctx, "ov_findings_by_group")
    result = default_simulation(ctx)

    eur = value[value.currency == "EUR"] if value is not None else pd.DataFrame()
    eur_value = float(eur.gross_amount.iloc[0]) if not eur.empty else None
    other = value[value.currency != "EUR"] if value is not None else pd.DataFrame()
    r2p = cycle[cycle.stage == "receipt_to_payment"] if cycle is not None else pd.DataFrame()
    total_dec = int(decisions.invoices.sum()) if decisions is not None and not decisions.empty else 0
    approved = int(decisions.loc[decisions.decision == "APPROVE_SIMULATED", "invoices"].sum()) if total_dec else 0
    reviewed = total_dec - approved
    open_reviews = int(open_rev.open_reviews.iloc[0]) if open_rev is not None else None
    exc_invoices = int(findings.invoices.max()) if findings is not None and not findings.empty else 0

    basis_legend()
    st.write("")
    kpi_row([
        {"label": "Invoices processed", "value": fmt_number(c.invoices), "basis": "measured",
         "note": f"{int(c.invoicing_suppliers)} invoicing suppliers"},
        {"label": "Suppliers", "value": fmt_number(c.suppliers), "basis": "measured", "note": "in the supplier master"},
        {"label": "Invoice value (EUR)", "value": fmt_money(eur_value), "basis": "measured",
         "note": ("plus " + ", ".join(f"{r.currency} {float(r.gross_amount):,.0f}" for r in other.itertuples())
                  + " (not converted)") if not other.empty else "gross"},
        {"label": "Avg. receipt → payment", "value": fmt_number(float(r2p.avg_hours.iloc[0]) / 24, 1, "days")
         if not r2p.empty else "—", "basis": "measured",
         "note": f"median {float(r2p.median_hours.iloc[0]) / 24:.1f} days" if not r2p.empty else ""},
        {"label": "Human review rate", "value": fmt_number(reviewed / total_dec * 100, 1, "%") if total_dec else "—",
         "basis": "simulated", "tone": "warn", "note": f"{reviewed} of {total_dec} invoices (agent decisions)"},
    ])
    st.write("")
    if result is not None:
        v = result.value
        kpi_row([
            {"label": "Automation rate", "value": f"{v('automation_rate_assisted'):.0f}%", "basis": "derived",
             "tone": "good", "note": f"baseline {v('automation_rate_baseline'):.1f}% · agent straight-through "
                                     f"{v('agent_straight_through_rate'):.0f}%"},
            {"label": "Exceptions detected", "value": fmt_number(reviewed), "basis": "measured", "tone": "warn",
             "note": f"invoices the agent routed to review; largest control group {exc_invoices}"},
            {"label": "Outstanding exceptions", "value": fmt_number(open_reviews), "basis": "measured",
             "tone": "bad" if open_reviews else "good", "note": "open human-review queue"},
            {"label": "Est. hours saved / year", "value": fmt_number(v("hours_saved_annual"), 0), "basis": "estimated",
             "note": f"{v('capacity_released_fte'):.2f} FTE capacity"},
            {"label": "Est. financial benefit / year", "value": fmt_money(v("realizable_savings_annual")),
             "basis": "estimated", "tone": "neutral",
             "note": f"net after running costs {fmt_money(v('net_annual_benefit'))}"},
        ])
    else:
        st.warning(st.session_state.get("simulation_input_error", "Simulation inputs are unavailable."))

    section("Management summary")
    facts = {"invoices": int(c.invoices), "suppliers": int(c.invoicing_suppliers), "eur_value": eur_value,
             "months": result.months_observed if result else "—",
             "cycle_median_days": float(r2p.median_hours.iloc[0]) / 24 if not r2p.empty else None,
             "straight_through": approved / total_dec * 100 if total_dec else None, "reviewed": reviewed,
             "open_reviews": open_reviews or 0}
    if result is not None:
        facts.update(hours_saved_annual=result.value("hours_saved_annual"),
                     automation_baseline=result.value("automation_rate_baseline"),
                     automation_assisted=result.value("automation_rate_assisted"),
                     realizable=result.value("realizable_savings_annual"), roi=result.value("roi_year1"),
                     break_even=result.value("break_even_invoices_per_month") or 0)
    st.markdown(f'<div class="tq-summary">{_md(management_summary(facts))}</div>', unsafe_allow_html=True)
    st.caption("Generated from the metrics on this page. Agent decisions are simulated; financial figures are "
               "estimates (see Business Impact for assumptions).")

    monthly = q(ctx, "ov_monthly")
    col1, col2 = st.columns(2)
    with col1:
        m = monthly.groupby("invoice_month", as_index=False)[["invoice_count", "paid_invoice_count"]].sum() \
            if monthly is not None and not monthly.empty else None
        if m is not None:
            m = m.melt(id_vars="invoice_month", var_name="series", value_name="invoices")
            m["series"] = m["series"].map({"invoice_count": "Invoices received", "paid_invoice_count": "Invoices paid"})
        charts.show(charts.line(m, "invoice_month", "invoices", color="series", title="Invoice processing trend",
                                labels={"invoice_month": "", "invoices": "Invoices"}))
    with col2:
        status = q(ctx, "ov_status")
        charts.show(charts.donut(status, "processing_status", "invoices", title="Invoice status distribution"))
    col3, col4 = st.columns(2)
    with col3:
        charts.show(charts.bar(monthly, "invoice_month", "gross_amount", color="currency",
                               title="Monthly invoice value (per currency, not converted)",
                               labels={"invoice_month": "", "gross_amount": "Gross amount"}))
    with col4:
        dm = q(ctx, "ov_decisions_monthly")
        charts.show(charts.bar(dm, "invoice_month", "invoices", color="route",
                               title="Automation vs manual processing (agent route per month, simulated)",
                               color_map={"Straight-through (agent)": theme.GREEN, "Human review": theme.AMBER},
                               labels={"invoice_month": "", "invoices": "Invoices"}),
                    "Run the exception agent to see processing routes.")
    col5, col6 = st.columns(2)
    with col5:
        f = findings.assign(check=findings.check_name.map(CHECK_LABELS).fillna(findings.check_name)) \
            if findings is not None else None
        charts.show(charts.bar(f, "invoices", "check", orientation="h",
                               title="Exception categories (invoices with non-informational findings)",
                               labels={"invoices": "Invoices", "check": ""}),
                    "Run the exception agent to see exception categories.")
    with col6:
        dep = q(ctx, "ov_departments")
        if dep is not None:
            dep = dep.assign(median_days=dep.median_hours_since_previous_event / 24)
        charts.show(charts.bar(dep, "department_name", "median_days",
                               title="Department performance (median days since previous event)",
                               hover=["event_count", "case_count"],
                               labels={"department_name": "", "median_days": "Median days"}),
                    "Run process discovery (Stage 3) to see department statistics.")
    footer()


def _md(text: str) -> str:
    import re  # noqa: PLC0415

    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
