"""Static analytical charts (PNG) of the Stage 3 Gold datasets.

Every chart is drawn from a Gold table of the current run; nothing is typed in by
hand. Process maps (DFG, process tree, Petri net) are rendered by pm4py in
:mod:`transmutiq.discovery.mining`; the directly-follows matrix here is drawn
from the same pm4py DFG and also works without Graphviz.

Style: one categorical blue for single-series bars, orange only to mark a second
category (extracted events, bottlenecks), a single-hue sequential ramp for
heatmaps, recessive grid, direct value labels on bars, a legend whenever two
series are shown. Values come from data; colours never encode rank.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd

from transmutiq.config.logging_config import get_logger
from transmutiq.data_platform.database import Database

logger = get_logger(__name__)

BLUE, ORANGE = "#257de0", "#f47230"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"
FOOTNOTE = "Synthetic data (fictional NordWerk GmbH) - TransmutIQ Stage 3 process discovery"


def _plt() -> Any:
    os.environ.setdefault("MPLBACKEND", "Agg")
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.rcParams.update({
        "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": TEXT_2, "xtick.color": TEXT_2,
        "ytick.color": TEXT, "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlecolor": TEXT,
        "axes.spines.top": False, "axes.titlepad": 20, "axes.spines.right": False, "figure.dpi": 100, "savefig.dpi": 150,
    })
    return plt


def _finish(fig: Any, ax: Any, path: Path, subtitle: str | None = None) -> str:
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    from matplotlib.ticker import FuncFormatter  # noqa: PLC0415

    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    if subtitle:
        ax.text(0, 1.01, subtitle, transform=ax.transAxes, fontsize=8, color=TEXT_2, va="bottom")
    fig.text(0.01, 0.005, FOOTNOTE, fontsize=7, color=TEXT_2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, facecolor="white")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.close(fig)
    return path.name


def _hbar(df: pd.DataFrame, label: str, value: str, title: str, xlabel: str, path: Path, *,
          highlight: pd.Series | None = None, legend: tuple[str, str] | None = None, fmt: str = "{:,.0f}",
          subtitle: str | None = None) -> str:
    plt = _plt()
    df = df.iloc[::-1].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(10, max(3.0, 0.32 * len(df) + 1.4)))
    colors = [ORANGE if (highlight is not None and bool(h)) else BLUE
              for h in (highlight.iloc[::-1] if highlight is not None else [False] * len(df))]
    bars = ax.barh(df[label], df[value], color=colors, height=0.62, edgecolor="white", linewidth=1)
    peak = float(df[value].max() or 1)
    for bar, v in zip(bars, df[value]):
        ax.text(bar.get_width() + peak * 0.01, bar.get_y() + bar.get_height() / 2, fmt.format(v),
                va="center", fontsize=8, color=TEXT)
    ax.set_xlim(0, peak * 1.12)
    ax.set_title(title, loc="left")
    ax.set_xlabel(xlabel)
    if legend:
        from matplotlib.patches import Patch  # noqa: PLC0415

        ax.legend(handles=[Patch(color=BLUE, label=legend[0]), Patch(color=ORANGE, label=legend[1])],
                  loc="lower right", frameon=False, fontsize=8)
    return _finish(fig, ax, path, subtitle)


def chart_variants(db: Database, out: Path, top: int = 15) -> str:
    df = db.execute("SELECT variant_id, case_count, share_of_cases, has_rework OR has_exception AS flagged "
                    "FROM gold.process_variants ORDER BY variant_rank LIMIT ?", [top]).df()
    total = db.scalar("SELECT count(*) FROM gold.process_variants")
    df["label"] = df["variant_id"] + "  (" + (df["share_of_cases"] * 100).round(1).astype(str) + "%)"
    return _hbar(df, "label", "case_count", f"Process variants: top {len(df)} of {total} by number of cases",
                 "Cases", out / "chart_variant_frequency.png", highlight=df["flagged"],
                 legend=("Straight-through variant", "Variant with rework or exception"),
                 subtitle="Variant sequences: process_variants.csv")


def chart_activities(db: Database, out: Path) -> str:
    plt = _plt()
    df = db.execute("SELECT activity, operational_event_count AS op, event_count - operational_event_count AS ex "
                    "FROM gold.process_activity_statistics ORDER BY event_count DESC").df().iloc[::-1]
    fig, ax = plt.subplots(figsize=(10, 0.3 * len(df) + 1.6))
    ax.barh(df["activity"], df["op"], color=BLUE, height=0.62, edgecolor="white", linewidth=1,
            label="Recorded by operational systems")
    ax.barh(df["activity"], df["ex"], left=df["op"], color=ORANGE, height=0.62, edgecolor="white", linewidth=1,
            label="Extracted from e-mails / tickets")
    peak = float((df["op"] + df["ex"]).max() or 1)
    for y, (o, e) in enumerate(zip(df["op"], df["ex"])):
        ax.text(o + e + peak * 0.01, y, f"{o + e:,}", va="center", fontsize=8, color=TEXT)
    ax.set_xlim(0, peak * 1.1)
    ax.set_title("Activity frequency in the mined event log", loc="left")
    ax.set_xlabel("Events")
    ax.legend(loc="lower right", frameon=False, fontsize=8)
    return _finish(fig, ax, out / "chart_activity_frequency.png")


def chart_waiting_times(db: Database, out: Path) -> str:
    plt = _plt()
    df = db.execute("SELECT segment, median_elapsed_hours AS med, p90_elapsed_hours AS p90, cases_observed, "
                    "cases_missing_end FROM gold.process_waiting_time_summary ORDER BY segment").df().iloc[::-1]
    df["label"] = df["segment"].str.slice(3).str.replace("_", " ") + "  (n=" + df["cases_observed"].astype(str) + ")"
    fig, ax = plt.subplots(figsize=(10, 0.55 * len(df) + 1.6))
    y = range(len(df))
    ax.barh([i + 0.18 for i in y], df["med"], height=0.34, color=BLUE, label="Median", edgecolor="white")
    ax.barh([i - 0.18 for i in y], df["p90"], height=0.34, color=ORANGE, label="90th percentile",
            edgecolor="white")
    for i, (m, p) in enumerate(zip(df["med"], df["p90"])):
        ax.text(m, i + 0.18, f" {m:,.1f}", va="center", fontsize=7.5, color=TEXT)
        ax.text(p, i - 0.18, f" {p:,.1f}", va="center", fontsize=7.5, color=TEXT)
    ax.set_yticks(list(y), df["label"])
    ax.set_xlim(0, float(df["p90"].max() or 1) * 1.12)
    ax.set_title("Observed elapsed time per lifecycle segment (hours)", loc="left")
    ax.set_xlabel("Hours between the two events (waiting + unrecorded work; not active processing time)")
    ax.legend(loc="upper right", frameon=False, fontsize=8)
    return _finish(fig, ax, out / "chart_waiting_times.png")


def chart_bottlenecks(db: Database, out: Path, top: int = 15) -> str:
    df = db.execute("SELECT item || CASE WHEN term_driven_wait THEN '  [term-driven]' ELSE '' END AS item, "
                    "total_elapsed_case_hours AS hours, is_bottleneck FROM gold.process_bottlenecks "
                    "WHERE scope = 'transition' ORDER BY total_elapsed_case_hours DESC LIMIT ?", [top]).df()
    return _hbar(df, "item", "hours", "Transitions by total elapsed case-hours", "Case-hours (sum of elapsed time)",
                 out / "chart_bottlenecks.png", highlight=df["is_bottleneck"],
                 legend=("Below bottleneck rule", "Meets documented bottleneck rule"),
                 subtitle="Rule and thresholds: process_bottlenecks.csv / PROCESS_DISCOVERY_METHODOLOGY.md")


def chart_rework(db: Database, out: Path) -> str:
    df = db.execute("SELECT rework_category, cases_with_rework FROM gold.process_rework_summary "
                    "ORDER BY cases_with_rework DESC").df()
    df["rework_category"] = df["rework_category"].str.replace("_", " ")
    return _hbar(df, "rework_category", "cases_with_rework", "Rework: cases with a repeated activity, by category",
                 "Cases", out / "chart_rework.png")


def chart_approval_delays(db: Database, out: Path) -> str:
    df = db.execute("SELECT coalesce(approver_role, 'unknown') AS role, median(approval_hours) AS med, count(*) n "
                    "FROM gold.process_approval_delays GROUP BY 1 ORDER BY med DESC").df()
    df["role"] = df["role"] + "  (n=" + df["n"].astype(str) + ")"
    return _hbar(df, "role", "med", "Approval delay: median hours from request to completion, by approver role",
                 "Hours", out / "chart_approval_delays.png", fmt="{:,.1f}")


def _heatmap(matrix: pd.DataFrame, title: str, path: Path, xlabel: str, ylabel: str) -> str:
    plt = _plt()
    from matplotlib.colors import LinearSegmentedColormap  # noqa: PLC0415

    cmap = LinearSegmentedColormap.from_list("blue_seq", ["#ffffff", "#cfe3fa", "#7fb2ee", BLUE, "#0b3f7a"])
    fig, ax = plt.subplots(figsize=(max(8, 0.42 * matrix.shape[1] + 4), max(4, 0.36 * matrix.shape[0] + 2)))
    values = matrix.to_numpy(dtype=float)
    im = ax.imshow(values, cmap=cmap, aspect="auto")
    ax.set_xticks(range(matrix.shape[1]), matrix.columns, rotation=60, ha="right", fontsize=7.5)
    ax.set_yticks(range(matrix.shape[0]), matrix.index, fontsize=7.5)
    peak = values.max() if values.size else 0
    for (r, c), v in pd.DataFrame(values).stack().items():
        if v > 0:
            ax.text(c, r, f"{int(v)}", ha="center", va="center", fontsize=6.5,
                    color="white" if v > peak * 0.55 else TEXT)
    ax.set_title(title, loc="left")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    ax.grid(False)
    fig.text(0.01, 0.005, FOOTNOTE, fontsize=7, color=TEXT_2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path.name


def chart_departments(db: Database, out: Path) -> str:
    df = db.execute("SELECT department_name, activity, sum(event_count) AS n FROM gold.process_activity_department "
                    "GROUP BY 1, 2").df()
    matrix = df.pivot_table(index="department_name", columns="activity", values="n", fill_value=0, aggfunc="sum")
    matrix = matrix[matrix.sum().sort_values(ascending=False).index]
    return _heatmap(matrix, "Department-level activity: events per department and activity",
                    out / "chart_department_activity.png", "Activity", "Department")


def chart_dfg_matrix(db: Database, out: Path) -> str:
    df = db.execute("SELECT from_activity, to_activity, frequency FROM discovery.pm4py_dfg").df()
    order = (db.execute("SELECT activity FROM gold.process_activity_statistics ORDER BY event_count DESC").df()
             ["activity"].tolist())
    matrix = (df.pivot_table(index="from_activity", columns="to_activity", values="frequency", fill_value=0)
              .reindex(index=[a for a in order if a in set(df["from_activity"])],
                       columns=[a for a in order if a in set(df["to_activity"])], fill_value=0))
    return _heatmap(matrix, "Directly-follows matrix (pm4py DFG): how often activity B directly follows A",
                    out / "chart_dfg_matrix.png", "Followed by (B)", "Activity (A)")


CHARTS = (chart_variants, chart_activities, chart_waiting_times, chart_bottlenecks, chart_rework,
          chart_approval_delays, chart_departments, chart_dfg_matrix)


def write_charts(db: Database, out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    errors: list[str] = []
    for chart in CHARTS:
        try:
            files.append(chart(db, out))
        except Exception as exc:  # noqa: BLE001 - one failed chart must not stop the rest
            errors.append(f"{chart.__name__}: {type(exc).__name__}: {exc}")
            logger.error("chart %s failed: %s", chart.__name__, exc)
    return {"files": files, "errors": errors}
