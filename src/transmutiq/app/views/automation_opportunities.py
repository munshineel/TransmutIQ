"""Page 3 — Automation Opportunities (Stage 4): ranked backlog, scoring breakdown, business case, scenarios."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    badge,
    empty_state,
    fmt_money,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
    table,
)
from transmutiq.app.state import AppContext, q

TIER_COLORS = {"A": theme.GREEN, "B": theme.BLUE, "C": theme.GREY}


def render(ctx: AppContext) -> None:
    page_header("Automation Opportunities", "Where automation pays off — Stage 4 weighted scoring and financial business "
                "case, calculated from measured volumes and documented assumptions.", eyebrow="Prioritise",
                meta="Scores and ROI as calculated in Stage 4 (not recalculated here)")
    backlog = q(ctx, "au_backlog")
    if backlog is None or backlog.empty:
        empty_state("The automation backlog is missing.", "Run `python scripts/run_prioritization.py`.")
        return
    portfolio = q(ctx, "au_portfolio")
    base = portfolio[portfolio.scenario == "base"].iloc[0] if portfolio is not None and len(portfolio) else None
    top = backlog.iloc[0]
    kpi_row([
        {"label": "Opportunities evaluated", "value": str(len(backlog)), "basis": "measured"},
        {"label": "Top priority", "value": str(top.opportunity_name), "note": f"score {top.priority_score:.1f} · tier "
         f"{top.priority_tier}", "basis": "derived"},
        {"label": "Annual hours saved (base)", "value": fmt_number(base.annual_hours_saved if base is not None else None),
         "basis": "estimated", "note": "portfolio, overlap-free effort pools"},
        {"label": "Implementation cost (base)", "value": fmt_money(base.implementation_cost if base is not None else None),
         "basis": "estimated"},
        {"label": "Portfolio ROI (base)", "value": fmt_number(base.portfolio_roi_pct if base is not None else None, 0, "%"),
         "basis": "estimated", "tone": "bad" if base is not None and base.portfolio_roi_pct < 0 else "good",
         "note": "first year; no opportunity pays back at current volume"
         if base is not None and base.opportunities_paying_back_within_horizon == 0 else ""},
    ])
    tabs = st.tabs(["Ranking", "Scoring breakdown", "Financial comparison", "Scenarios", "Evidence & assumptions",
                    "Opportunity detail"])
    with tabs[0]:
        b = backlog.assign(label=lambda d: d.priority_rank.astype(str) + ". " + d.opportunity_name)
        charts.show(charts.bar(b, "priority_score", "label", orientation="h", color="priority_tier",
                               color_map=TIER_COLORS, title="Ranked automation opportunities (weighted priority score)",
                               hover=["evidence_quality", "score_coverage", "recommendation"],
                               labels={"priority_score": "Priority score (0–100)", "label": ""}))
        cols = ["priority_rank", "opportunity_id", "opportunity_name", "implemented_in_stage", "priority_score",
                "priority_tier", "monthly_transaction_volume", "current_manual_hours_per_month",
                "annual_gross_benefit", "implementation_cost", "roi_pct", "payback_months", "payback_status",
                "evidence_quality", "recommendation"]
        table(backlog[[c for c in cols if c in backlog.columns]])
    scores = q(ctx, "au_scores")
    with tabs[1]:
        if scores is not None and not scores.empty:
            charts.show(charts.bar(scores, "weighted_contribution", "opportunity_name", color="dimension",
                                   orientation="h", title="Scoring dimension breakdown (weighted contributions)",
                                   labels={"weighted_contribution": "Contribution to score", "opportunity_name": ""},
                                   height=460))
            st.caption("Each bar segment = normalised dimension score × effective weight. Imputed dimensions use the "
                       "documented missing-value policy.")
    with tabs[2]:
        fin = backlog.melt(id_vars="opportunity_name", value_vars=["annual_gross_benefit", "annual_recurring_cost",
                                                                    "implementation_cost"],
                           var_name="measure", value_name="EUR")
        fin["measure"] = fin["measure"].map({"annual_gross_benefit": "Annual gross benefit",
                                             "annual_recurring_cost": "Annual recurring cost",
                                             "implementation_cost": "Implementation cost"})
        charts.show(charts.bar(fin, "opportunity_name", "EUR", color="measure", barmode="group",
                               title="Financial comparison per opportunity (base scenario, estimates)",
                               color_map={"Annual gross benefit": theme.GREEN, "Annual recurring cost": theme.AMBER,
                                          "Implementation cost": theme.GREY}, labels={"opportunity_name": ""},
                               height=420))
        st.markdown(badge("estimated") + " Released capacity is not counted as cash: annual gross benefit = hours "
                    "saved × labour cost × realizable-savings factor.", unsafe_allow_html=True)
    with tabs[3]:
        sc = q(ctx, "au_scenarios")
        if sc is not None and not sc.empty:
            charts.show(charts.bar(sc, "opportunity_name", "net_annual_benefit", color="scenario", barmode="group",
                                   title="Net annual benefit by scenario (estimates)",
                                   color_map={"conservative": theme.GREY, "base": theme.BLUE,
                                              "optimistic": theme.GREEN}, labels={"opportunity_name": ""}))
            table(sc)
        if portfolio is not None:
            section("Portfolio summary")
            table(portfolio)
    with tabs[4]:
        feas = q(ctx, "au_feasibility")
        section("Feasibility and evidence quality")
        table(feas)
        if scores is not None:
            measured_share = scores.groupby("opportunity_name").is_measured.mean().reset_index()
            measured_share["share_measured_pct"] = measured_share.is_measured * 100
            charts.show(charts.bar(measured_share, "share_measured_pct", "opportunity_name", orientation="h",
                                   title="Evidence quality: share of scoring dimensions that are measured",
                                   labels={"share_measured_pct": "% measured", "opportunity_name": ""}))
        assumptions = q(ctx, "au_assumptions")
        with st.expander("All scoring and financial assumptions"):
            table(assumptions, height=360)
    with tabs[5]:
        pick = st.selectbox("Opportunity", backlog.opportunity_name, key="au_pick")
        row = backlog[backlog.opportunity_name == pick].iloc[0]
        cat = q(ctx, "au_catalogue")
        crow = cat[cat.opportunity_id == row.opportunity_id].iloc[0] if cat is not None else None
        st.markdown(f"### {row.opportunity_id} · {pick}")
        if crow is not None:
            st.write(crow.description)
            st.caption(f"Approach: {crow.automation_approach} · built in: {crow.implemented_in_stage}")
        kpi_row([
            {"label": "Priority score", "value": f"{row.priority_score:.1f}", "basis": "derived",
             "note": f"rank {int(row.priority_rank)}, tier {row.priority_tier}"},
            {"label": "Volume / month", "value": fmt_number(row.monthly_transaction_volume, 1), "basis": "measured"},
            {"label": "Manual hours / month", "value": fmt_number(row.current_manual_hours_per_month, 2),
             "basis": "estimated"},
            {"label": "ROI (base)", "value": fmt_number(row.roi_pct, 0, "%"), "basis": "estimated",
             "tone": "bad" if pd.notna(row.roi_pct) and row.roi_pct < 0 else "good"},
            {"label": "Payback", "value": fmt_number(row.payback_months, 1, "months")
             if pd.notna(row.payback_months) else "none", "basis": "estimated", "note": str(row.payback_status)},
        ])
        if scores is not None:
            table(scores[scores.opportunity_id == row.opportunity_id][
                ["dimension", "raw_value", "unit", "evidence_type", "is_measured", "normalized_score",
                 "effective_weight_pct", "weighted_contribution", "evidence_note"]])
        if crow is not None and crow.assumption_notes:
            st.info(f"Assumption notes: {crow.assumption_notes}")
    footer()
