"""Page 8 — Data Platform: warehouse status, schemas, tables, freshness, quality, lineage, exports, downloads."""

from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    badge,
    empty_state,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
    table,
)
from transmutiq.app.services import export_service
from transmutiq.app.services.data_service import APPROVED_SCHEMAS, DataUnavailable
from transmutiq.app.services.export_service import frame_to_csv_bytes
from transmutiq.app.state import AppContext, q

LAYER_ORDER = ["bronze", "silver", "gold", "metadata", "discovery", "prioritization", "document_intelligence",
               "exception_agent", "simulation"]
LINEAGE = """digraph L { rankdir=LR; bgcolor="transparent"; node [shape=box, style="rounded,filled", fontname="Helvetica",
fontsize=10, color="#93B4F5", fillcolor="#EFF6FF"]; edge [color="#64748B"];
raw [label="Stage 1\\nsynthetic CSV/Parquet\\n(data/raw)"]; gt [label="evaluation labels\\n(separate folder, evaluation only)",
fillcolor="#FEE2E2", color="#DC2626"];
bronze [label="Bronze\\nraw + lineage"]; silver [label="Silver\\nstandardised + DQ flags"];
gold [label="Gold (SQL)\\nfacts, KPIs"]; disc [label="Stage 3\\ndiscovery + gold.process_*"];
prio [label="Stage 4\\nprioritization + gold.automation_*"]; docs [label="Stage 5\\ndocument_intelligence"];
agent [label="Stage 6\\nexception_agent"]; chat [label="Stage 7\\nchatbot (read-only)"];
sim [label="Stage 8\\nsimulation"]; app [label="Streamlit app"]; pbi [label="exports/powerbi\\n(optional)"];
raw -> bronze -> silver -> gold; gold -> disc; silver -> disc; gold -> prio; disc -> prio; silver -> agent;
docs -> agent; gold -> chat; agent -> chat; gold -> sim; agent -> sim; disc -> app; prio -> app; docs -> app;
agent -> app; chat -> app; sim -> app; gold -> pbi; agent -> pbi; sim -> pbi;
}"""


def render(ctx: AppContext) -> None:
    page_header("Data Platform", "Transparency into the DuckDB warehouse behind every page: layers, tables, freshness, "
                "quality, lineage and exports.", eyebrow="Measure", meta="Read-only · approved datasets only")
    if not ctx.warehouse.exists:
        st.error(f"DuckDB warehouse not found at `{ctx.db_path}`. Run `python scripts/run_data_pipeline.py "
                 "--full-refresh` (offline).")
        return
    try:
        inv = ctx.warehouse.inventory()
    except DataUnavailable as exc:
        st.error(str(exc))
        return
    runs = q(ctx, "dp_pipeline_runs")
    company = q(ctx, "dp_company")
    size_mb = ctx.db_path.stat().st_size / 1024 / 1024
    last_run = runs.iloc[0] if runs is not None and len(runs) else None
    kpi_row([
        {"label": "DuckDB connection", "value": "Connected", "tone": "good",
         "note": f"{ctx.db_path.name} · {size_mb:.1f} MB · read-only"},
        {"label": "Schemas / tables", "value": f"{inv['schema'].nunique()} / {len(inv)}", "basis": "measured"},
        {"label": "Rows in warehouse", "value": fmt_number(inv.rows.sum()), "basis": "measured"},
        {"label": "Last pipeline run", "value": str(last_run.finished_at)[:16] if last_run is not None else "—",
         "note": f"status {last_run.status} · quality {last_run.quality_status}" if last_run is not None else ""},
        {"label": "Data snapshot", "value": str(company.snapshot_date.iloc[0])[:10] if company is not None else "—",
         "note": "synthetic history end date"},
    ])
    st.caption(f"Database file modified {datetime.fromtimestamp(ctx.warehouse.modified):%Y-%m-%d %H:%M}.")
    tabs = st.tabs(["Layers & tables", "Data quality", "Lineage", "Explore & download", "Exports"])
    with tabs[0]:
        by = inv.groupby("schema", as_index=False).agg(tables=("table", "count"), rows=("rows", "sum"))
        by["order"] = by["schema"].map({s: i for i, s in enumerate(LAYER_ORDER)}).fillna(99)
        by = by.sort_values("order").drop(columns="order")
        charts.show(charts.bar(by, "schema", "rows", title="Rows per schema (Bronze → Silver → Gold → stage outputs)",
                               hover=["tables"], labels={"schema": "", "rows": "Rows"}))
        schema = st.selectbox("Schema", by["schema"], key="dp_schema")
        table(inv[inv["schema"] == schema], height=360)
        ing = q(ctx, "dp_ingestion")
        with st.expander("Bronze ingestion log (source files, checksums, record counts)"):
            table(ing)
    with tabs[1]:
        dq = q(ctx, "dp_quality")
        if dq is None or dq.empty:
            empty_state("No data-quality results.")
        else:
            charts.show(charts.bar(dq, "check_category", "checks", color="status", barmode="group",
                                   title="Data-quality checks by category and status",
                                   color_map={"pass": theme.GREEN, "flagged": theme.AMBER, "fail": theme.RED},
                                   labels={"check_category": "", "checks": "Checks"}))
            table(dq)
            st.caption("'flagged' business anomalies (e.g. VAT mismatches) are expected in the synthetic data and are "
                       "preserved for detection; technical defects would block the pipeline.")
    with tabs[2]:
        st.graphviz_chart(LINEAGE)
        st.markdown(f"{badge('ok', 'Isolated')} The evaluation-label folder is never loaded into the warehouse, the app, the "
                    "chatbot, the simulation or any export; it is read only by the separate evaluation script.",
                    unsafe_allow_html=True)
    with tabs[3]:
        approved = inv[inv.approved_for_download]
        st.caption("Approved analytical schemas: " + ", ".join(sorted(APPROVED_SCHEMAS)) + " and the Stage 6 summary "
                   "views. Bronze/Silver tables (bank details, contact data) are not downloadable here.")
        choice = st.selectbox("Dataset", (approved["schema"] + "." + approved["table"]).tolist(), key="dp_ds")
        if choice:
            try:
                full = ctx.warehouse.preview(choice, limit=0)
            except (PermissionError, DataUnavailable) as exc:
                st.error(str(exc))
            else:
                st.caption(f"{len(full):,} rows · {len(full.columns)} columns")
                table(full.head(200), height=360)
                c1, c2 = st.columns(2)
                c1.download_button("Download CSV", frame_to_csv_bytes(full), f"{choice.replace('.', '_')}.csv",
                                   "text/csv", key="dp_dl_csv")
                try:
                    import io  # noqa: PLC0415

                    buf = io.BytesIO()
                    full.to_parquet(buf, index=False)
                    c2.download_button("Download Parquet", buf.getvalue(), f"{choice.replace('.', '_')}.parquet",
                                       "application/octet-stream", key="dp_dl_pq")
                except Exception:  # noqa: BLE001 - pyarrow edge cases; CSV stays available
                    c2.caption("Parquet download unavailable for this dataset.")
    with tabs[4]:
        _exports_tab(ctx)
    footer()


def _exports_tab(ctx: AppContext) -> None:
    exports = ctx.settings.exports_dir
    rows = []
    for sub in ("csv", "parquet", "powerbi", "process_discovery", "document_intelligence", "exception_agent",
                "simulation", "reports"):
        d = exports / sub
        files = [p for p in d.rglob("*") if p.is_file()] if d.exists() else []
        rows.append({"folder": f"exports/{sub}", "files": len(files),
                     "last_modified": datetime.fromtimestamp(max(p.stat().st_mtime for p in files)).strftime(
                         "%Y-%m-%d %H:%M") if files else "—"})
    table(pd.DataFrame(rows))
    manifest = exports / "powerbi" / export_service.MANIFEST
    if manifest.exists():
        m = json.loads(manifest.read_text(encoding="utf-8"))
        st.caption(f"Stage 8 Power BI manifest: {len(m['datasets'])} datasets, generated {m['generated_at']}.")
    if st.button("Export Power BI datasets", key="dp_pbi"):
        with st.spinner("Writing CSV, Parquet, semantic model and DAX measures…"):
            m = export_service.export_powerbi(ctx.db_path, exports)
        st.success(f"{len(m['datasets'])} datasets written to exports/powerbi (+ csv, parquet); "
                   f"{len(m['skipped'])} skipped.")
        for s in m["skipped"]:
            st.caption(f"Skipped {s['dataset']}: {s['reason']}")
    st.caption("Power BI is optional; see docs/powerbi/POWER_BI_INTEGRATION.md.")
