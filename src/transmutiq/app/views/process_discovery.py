"""Page 2 — Process Discovery (Stage 3): discovered maps, variants, waiting times, bottlenecks, rework, cases."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import empty_state, fmt_number, footer, kpi_row, page_header, section, table
from transmutiq.app.services import discovery_service as disc
from transmutiq.app.state import AppContext, q


@st.cache_data(show_spinner=False, max_entries=16)
def _discover(db_path: str, mtime: float, key: tuple) -> dict:
    from pathlib import Path  # noqa: PLC0415

    from transmutiq.app.services.data_service import Warehouse  # noqa: PLC0415

    log = Warehouse(Path(db_path)).query("pd_mining_log")
    date_from, date_to, suppliers, activity = key
    return disc.run_discovery(disc.filter_log(log, date_from=date_from, date_to=date_to,
                                              suppliers=list(suppliers) or None, activity=activity))


def render(ctx: AppContext) -> None:
    page_header("Process Discovery", "How invoices actually flow through AP — discovered with pm4py from operational "
                "events and communications (Stage 3).", eyebrow="Discover", meta="Event log: operational + extracted")
    log = q(ctx, "pd_mining_log")
    if log is None:
        empty_state("Process discovery outputs are missing.", "Run `python scripts/run_process_discovery.py --mock`.")
        return
    summary = q(ctx, "pd_summary")
    sv = {r.metric: (r.value_numeric if pd.notna(r.value_numeric) else r.value_text)
          for r in summary.itertuples()} if summary is not None else {}
    variants = q(ctx, "pd_variants")
    kpi_row([
        {"label": "Cases", "value": fmt_number(log.case_id.nunique()), "basis": "measured"},
        {"label": "Mining events", "value": fmt_number(len(log)), "basis": "measured",
         "note": f"{int((log.source_type != 'process_event').sum())} extracted from e-mails/tickets"},
        {"label": "Activities", "value": fmt_number(log.activity.nunique()), "basis": "measured"},
        {"label": "Process variants", "value": fmt_number(len(variants)) if variants is not None else "—",
         "basis": "measured", "note": "unique activity sequences"},
        {"label": "Top variant share", "value": fmt_number(float(variants.share_of_cases.iloc[0]) * 100, 1, "%")
         if variants is not None and len(variants) else "—", "basis": "measured"},
    ])

    with st.expander("Filters — date, supplier, activity (re-runs pm4py discovery on the filtered log)", expanded=False):
        ts = pd.to_datetime(log.event_timestamp)
        c1, c2, c3 = st.columns([1.2, 1.6, 1.2])
        with c1:
            rng = st.date_input("Case start between", value=(ts.min().date(), ts.max().date()),
                                min_value=ts.min().date(), max_value=ts.max().date(), key="pd_dates")
        sup = q(ctx, "pd_suppliers")
        with c2:
            sup_names = dict(zip(sup.supplier_id, sup.supplier_name, strict=True)) if sup is not None else {}
            chosen = st.multiselect("Suppliers", options=list(sup_names), format_func=lambda s: f"{sup_names[s]} ({s})",
                                    key="pd_suppliers")
        with c3:
            act = st.selectbox("Cases containing activity", ["(any)"] + sorted(log.activity.unique()), key="pd_activity")
    d_from, d_to = (rng if isinstance(rng, tuple) and len(rng) == 2 else (None, None))
    key = (d_from, d_to, tuple(sorted(chosen)), None if act == "(any)" else act)
    filtered = key != (ts.min().date(), ts.max().date(), (), None)
    with st.spinner("Running pm4py discovery…"):
        result = _discover(str(ctx.db_path), ctx.warehouse.modified, key)

    tabs = st.tabs(["Process map", "Variants", "Activities & departments", "Waiting times & bottlenecks",
                    "Rework & deviations", "Case explorer"])
    with tabs[0]:
        _map_tab(ctx, result, filtered)
    with tabs[1]:
        _variants_tab(variants, result, filtered)
    with tabs[2]:
        _activities_tab(ctx)
    with tabs[3]:
        _waiting_tab(ctx)
    with tabs[4]:
        _rework_tab(ctx)
    with tabs[5]:
        _cases_tab(ctx)
    footer()


def _map_tab(ctx: AppContext, result: dict, filtered: bool) -> None:
    if not result.get("ok"):
        empty_state("No process map: " + "; ".join(result.get("errors") or ["insufficient events"]),
                    "Widen the filters.")
        return
    d = result["diagnostics"]
    st.caption(f"Directly-follows graph discovered by pm4py on {d['cases']} cases / {d['events']} events"
               + (" (filtered)" if filtered else " (full log)") + ". Numbers on edges are transition counts.")
    top = max(result["dfg"].values())
    c1, c2 = st.columns([3, 1])
    with c2:
        min_count = st.slider("Hide edges below", 1, max(2, top), max(1, int(top * 0.02)), key="pd_min_edge")
        perf = st.toggle("Show median hours on edges", key="pd_perf")
        st.caption(f"Inductive Miner model discovered: {'yes' if result['model_discovered'] else 'no'}")
        for a in result.get("algorithms", []):
            st.caption(f"• {a['algorithm'].split(' (')[0]} — {a['status']}")
    with c1:
        dot = disc.dfg_dot(result, min_count=min_count, show_performance=perf)
        if dot:
            st.graphviz_chart(dot)
        else:
            empty_state("All edges are below the threshold.")
    maps = ctx.project_root / "exports" / "process_discovery" / "maps"
    pngs = {"Inductive Miner — Petri net": "process_model_inductive_petri_net.png",
            "Inductive Miner — process tree": "process_model_inductive_process_tree.png",
            "DFG main paths (pm4py rendering)": "process_map_dfg_main_paths.png"}
    available = {k: maps / v for k, v in pngs.items() if (maps / v).exists()}
    if available:
        with st.expander("pm4py renderings of the full-log models (Stage 3 exports)"):
            choice = st.radio("Model", list(available), horizontal=True, key="pd_model_img")
            st.image(str(available[choice]))
    trans = q(ctx, "pd_transitions")
    section("Transitions", "Observed hand-overs between activities (full log).")
    table(trans, height=280)


def _variants_tab(variants: pd.DataFrame | None, result: dict, filtered: bool) -> None:
    if variants is None or variants.empty:
        empty_state("No variants available.")
        return
    top_n = st.slider("Variants shown", 5, min(40, len(variants)), min(15, len(variants)), key="pd_var_n")
    v = variants.head(top_n).assign(label=lambda d: "V" + d.variant_rank.astype(str))
    charts.show(charts.bar(v, "case_count", "label", orientation="h", title="Process variant frequency (full log)",
                           hover=["activity_count", "has_rework", "has_exception", "median_throughput_hours"],
                           labels={"case_count": "Cases", "label": ""}))
    pick = st.selectbox("Inspect variant", v.label, key="pd_var_pick")
    row = v[v.label == pick].iloc[0]
    st.markdown(f"**{pick}** · {int(row.case_count)} cases ({row.share_of_cases * 100:.1f}%) · "
                f"median throughput {row.median_throughput_hours / 24:.1f} days · rework: {bool(row.has_rework)} · "
                f"exception: {bool(row.has_exception)} · example case `{row.example_case_id}`")
    st.code(row.variant.replace(",", " →"), language=None)
    if filtered and result.get("variants"):
        section("Variants in the filtered log (pm4py)")
        fv = pd.DataFrame([{"variant": k, "cases": n} for k, n in list(result["variants"].items())[:15]])
        table(fv)


def _activities_tab(ctx: AppContext) -> None:
    act = q(ctx, "pd_activity")
    charts.show(charts.bar(act, "event_count", "activity", orientation="h", title="Activity frequency",
                           hover=["case_count", "repeat_event_count", "employee_event_count"],
                           labels={"event_count": "Events", "activity": ""}, height=520))
    dep = q(ctx, "pd_department")
    if dep is not None and not dep.empty:
        pivot = dep.groupby(["department_name", "activity"], as_index=False)["event_count"].sum()
        charts.show(charts.bar(pivot, "event_count", "department_name", color="activity", orientation="h",
                               title="Department-level activity", labels={"event_count": "Events",
                                                                          "department_name": ""}, height=420))


def _waiting_tab(ctx: AppContext) -> None:
    ws = q(ctx, "pd_waiting_summary")
    section("Waiting-time analysis", "Elapsed time between activities (observed timestamps; not active working time).")
    table(ws)
    w = q(ctx, "pd_waiting")
    if w is not None and not w.empty:
        seg = st.selectbox("Distribution for segment", sorted(w.segment.unique()), key="pd_seg")
        charts.show(charts.histogram(w[w.segment == seg], "elapsed_hours", title=f"Elapsed hours — {seg}", nbins=40,
                                     labels={"elapsed_hours": "Hours"}))
    b = q(ctx, "pd_bottlenecks")
    section("Bottlenecks", "Ranked by documented indicators: median, P90, share over threshold, affected cases.")
    if b is not None and not b.empty:
        flagged = b[b.is_bottleneck]
        charts.show(charts.bar(flagged.head(12), "median_hours", "item", orientation="h",
                               title="Bottleneck ranking (median hours)", hover=["p90_hours", "affected_cases",
                                                                               "share_over_threshold"],
                               labels={"median_hours": "Median hours", "item": ""}),
                    "No item meets the bottleneck criteria.")
        table(b, height=280)


def _rework_tab(ctx: AppContext) -> None:
    r = q(ctx, "pd_rework")
    c1, c2 = st.columns(2)
    with c1:
        charts.show(charts.bar(r[r.cases_with_rework > 0] if r is not None else None, "cases_with_rework", "activity",
                               orientation="h", title="Rework: cases with repeated activities",
                               labels={"cases_with_rework": "Cases", "activity": ""}), "No rework found.")
    with c2:
        loops = q(ctx, "pd_rework_loops")
        section("Rework loops")
        table(loops)
    ds = q(ctx, "pd_deviation_summary")
    section("Process deviations", "Observable deviations / missing-event indicators — not proof of a failure.")
    if ds is not None and not ds.empty:
        charts.show(charts.bar(ds, "occurrences", "deviation_type", orientation="h", color="indicator_class",
                               title="Deviation indicators", labels={"occurrences": "Occurrences",
                                                                     "deviation_type": ""}))
    dev = q(ctx, "pd_deviations")
    with st.expander("All deviation records"):
        table(dev, height=300)


def _cases_tab(ctx: AppContext) -> None:
    cases = q(ctx, "pd_cases")
    if cases is None or cases.empty:
        empty_state("No cases.")
        return
    c1, c2 = st.columns([1, 2])
    with c1:
        only = st.radio("Show", ["All cases", "With rework", "With exceptions"], key="pd_case_filter")
        pool = cases if only == "All cases" else cases[cases.has_rework] if only == "With rework" else \
            cases[cases.has_exception]
        case = st.selectbox("Case", pool.case_id, key="pd_case")
    row = cases[cases.case_id == case].iloc[0]
    with c2:
        st.markdown(f"**{case}** · invoice `{row.invoice_id}` · supplier `{row.supplier_id}` · variant "
                    f"`{row.variant_id}` · {int(row.event_count)} events · throughput "
                    f"{row.throughput_hours / 24:.1f} days · status {row.observed_case_status}")
        if row.exception_categories:
            st.caption(f"Exception categories: {row.exception_categories}")
    ev = q(ctx, "pd_case_events", case_id=case)
    table(ev, height=360)
    st.caption("Source type and extraction method show whether an event came from the operational system or was "
               "extracted from an e-mail/ticket (rules or LLM).")
    _ = theme  # palette shared with charts
