"""Stage 3 process discovery on a filtered event log (for the Process Discovery page).

The page's filters (date range, suppliers, cases containing an activity) select events from
``discovery.event_log``; the filtered log is mined with the existing Stage 3 functions
(:func:`transmutiq.discovery.mining.to_pm4py_dataframe` and :func:`transmutiq.discovery.mining.discover`), i.e. real
pm4py algorithms. The Graphviz DOT text produced here only *draws* the discovered directly-follows graph; it never
adds nodes or edges that pm4py did not discover.
"""

from __future__ import annotations

import html
from dataclasses import asdict
from datetime import date
from typing import Any

import pandas as pd

from transmutiq.discovery.mining import discover, to_pm4py_dataframe


def filter_log(log: pd.DataFrame, *, date_from: date | None = None, date_to: date | None = None,
               suppliers: list[str] | None = None, activity: str | None = None) -> pd.DataFrame:
    """Events of cases matching the filters (case-level filters keep whole cases)."""
    if log.empty:
        return log
    df = log.copy()
    ts = pd.to_datetime(df["event_timestamp"])
    starts = ts.groupby(df["case_id"]).transform("min").dt.date
    keep = pd.Series(True, index=df.index)
    if date_from:
        keep &= starts >= date_from
    if date_to:
        keep &= starts <= date_to
    if suppliers:
        keep &= df["supplier_id"].isin(suppliers)
    df = df[keep]
    if activity:
        cases = set(df.loc[df["activity"] == activity, "case_id"])
        df = df[df["case_id"].isin(cases)]
    return df


def run_discovery(log: pd.DataFrame) -> dict[str, Any]:
    """pm4py DFG, performance DFG, variants and Inductive Miner on the (filtered) log; plain, cacheable output."""
    if log.empty:
        return {"ok": False, "errors": ["no events match the filters"], "dfg": {}, "variants": {}}
    df = to_pm4py_dataframe(log.assign(include_in_mining=True))
    res = discover(df, conformance=False)
    return {
        "ok": bool(res.dfg), "errors": res.errors, "diagnostics": asdict(res.diagnostics),
        "dfg": {f"{a}→{b}": n for (a, b), n in res.dfg.items()},
        "start_activities": res.start_activities, "end_activities": res.end_activities,
        "performance_median_hours": {f"{a}→{b}": round(s.get("median", 0.0) / 3600, 2)
                                     for (a, b), s in res.performance_dfg.items()},
        "variants": {" → ".join(k): v for k, v in sorted(res.variants.items(), key=lambda kv: -kv[1])},
        "algorithms": res.algorithms, "metrics": res.metrics, "model_discovered": res.model_discovered,
        "activity_counts": {str(k): int(v) for k, v in df["concept:name"].value_counts().items()},
    }


def dfg_dot(result: dict[str, Any], *, min_count: int = 1, show_performance: bool = False) -> str | None:
    """Graphviz DOT for the discovered DFG, keeping edges with at least ``min_count`` observations."""
    edges = [(k.split("→", 1), n) for k, n in result.get("dfg", {}).items() if n >= min_count]
    if not edges:
        return None
    counts = result.get("activity_counts", {})
    nodes = sorted({a for (a, b), _ in edges} | {b for (a, b), _ in edges})
    top = max(n for _, n in edges)
    lines = ['digraph DFG {', 'rankdir=TB; bgcolor="transparent"; nodesep=0.35; ranksep=0.45;',
             'node [shape=box, style="rounded,filled", fillcolor="#EFF6FF", color="#93B4F5", fontname="Helvetica", '
             'fontsize=10];', 'edge [fontname="Helvetica", fontsize=9, color="#64748B"];']
    for n in nodes:
        label = html.escape(f"{n}\\n{counts.get(n, '')}")
        lines.append(f'"{html.escape(n)}" [label="{label}"];')
    perf = result.get("performance_median_hours", {})
    for (a, b), n in edges:
        width = 0.6 + 3.0 * n / top
        label = f"{perf.get(a + '→' + b, 0):.1f} h" if show_performance else str(n)
        color = "#2563EB" if n / top > 0.5 else "#64748B"
        lines.append(f'"{html.escape(a)}" -> "{html.escape(b)}" [label="{label}", penwidth={width:.2f}, '
                     f'color="{color}"];')
    starts = [s for s in result.get("start_activities", {}) if s in nodes]
    ends = [e for e in result.get("end_activities", {}) if e in nodes]
    if starts:
        lines.append('"●" [shape=circle, label="", width=0.18, style=filled, fillcolor="#16A34A", color="#16A34A"];')
        lines += [f'"●" -> "{html.escape(s)}" [style=dashed];' for s in starts]
    if ends:
        lines.append('"■" [shape=square, label="", width=0.18, style=filled, fillcolor="#DC2626", color="#DC2626"];')
        lines += [f'"{html.escape(e)}" -> "■" [style=dashed];' for e in ends]
    lines.append("}")
    return "\n".join(lines)
