"""Process mining with pm4py: event-log construction, discovery, conformance, variants and process maps.

All models are discovered by pm4py algorithms from the validated event log
(``include_in_mining``). Nothing here draws a process by hand: the process maps are
pm4py's own renderings of the discovered DFG, process tree and Petri net (via
Graphviz). When the Graphviz ``dot`` program is not installed, pm4py cannot render
images; the pipeline then still writes the Graphviz source (``.dot``) of every
model and a directly-follows matrix chart, and reports the missing renderer.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from transmutiq.config.logging_config import get_logger

logger = get_logger(__name__)

CASE_KEY, ACTIVITY_KEY, TIMESTAMP_KEY = "case:concept:name", "concept:name", "time:timestamp"
VARIANT_SEPARATOR = " -> "


def import_pm4py() -> Any:
    """Import pm4py quietly (it prints a licence banner and progress bars to the console)."""
    os.environ.setdefault("TQDM_DISABLE", "1")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        import pm4py  # noqa: PLC0415 - heavy optional import kept local
    return pm4py


def graphviz_available() -> bool:
    return shutil.which("dot") is not None


class EventLogError(ValueError):
    """The event log is not suitable for discovery (reason in the message)."""


@dataclass
class LogDiagnostics:
    events: int
    cases: int
    activities: int
    start_activities: dict[str, int]
    end_activities: dict[str, int]
    min_timestamp: str | None
    max_timestamp: str | None
    cases_with_single_event: int
    timestamp_ties: int
    suitable: bool
    reasons: list[str] = field(default_factory=list)


def to_pm4py_dataframe(log: pd.DataFrame) -> pd.DataFrame:
    """pm4py-formatted dataframe of the mining events, in a stable order.

    Order within a case: timestamp, then source priority (operational first), then event id,
    so that equal timestamps never produce a run-dependent sequence.
    """
    pm4py = import_pm4py()
    mined = log[log["include_in_mining"]].copy()
    mined = mined.sort_values(["case_id", "event_timestamp", "source_priority", "event_id"]).reset_index(drop=True)
    df = pd.DataFrame({
        "case_id": mined["case_id"].astype(str),
        "activity": mined["activity"].astype(str),
        "timestamp": pd.to_datetime(mined["event_timestamp"]),
        "event_id": mined["event_id"].astype(str),
        "source_type": mined["source_type"].astype(str),
        "extraction_method": mined["extraction_method"].astype(str),
        "department_id": mined["department_id"].astype(object),
        "performer_type": mined["performer_type"].astype(str),
    })
    with contextlib.redirect_stdout(io.StringIO()):
        return pm4py.format_dataframe(df, case_id="case_id", activity_key="activity", timestamp_key="timestamp")


def diagnose(df: pd.DataFrame) -> LogDiagnostics:
    reasons: list[str] = []
    events, cases = len(df), int(df[CASE_KEY].nunique()) if len(df) else 0
    activities = int(df[ACTIVITY_KEY].nunique()) if len(df) else 0
    if events == 0:
        reasons.append("event log is empty")
    if cases < 2:
        reasons.append(f"only {cases} case(s); discovery needs at least 2")
    if activities < 2:
        reasons.append(f"only {activities} activity name(s); discovery needs at least 2")
    if len(df) and df[TIMESTAMP_KEY].isna().any():
        reasons.append("events without timestamp in the mining log")
    starts = df.groupby(CASE_KEY)[ACTIVITY_KEY].first().value_counts().to_dict() if len(df) else {}
    ends = df.groupby(CASE_KEY)[ACTIVITY_KEY].last().value_counts().to_dict() if len(df) else {}
    sizes = df.groupby(CASE_KEY).size() if len(df) else pd.Series(dtype=int)
    ties = int(df.duplicated([CASE_KEY, TIMESTAMP_KEY]).sum()) if len(df) else 0
    return LogDiagnostics(
        events=events, cases=cases, activities=activities,
        start_activities={str(k): int(v) for k, v in starts.items()},
        end_activities={str(k): int(v) for k, v in ends.items()},
        min_timestamp=str(df[TIMESTAMP_KEY].min()) if len(df) else None,
        max_timestamp=str(df[TIMESTAMP_KEY].max()) if len(df) else None,
        cases_with_single_event=int((sizes == 1).sum()), timestamp_ties=ties,
        suitable=not reasons, reasons=reasons)


@dataclass
class DiscoveryResult:
    diagnostics: LogDiagnostics
    dfg: dict[tuple[str, str], int] = field(default_factory=dict)
    start_activities: dict[str, int] = field(default_factory=dict)
    end_activities: dict[str, int] = field(default_factory=dict)
    performance_dfg: dict[tuple[str, str], dict[str, float]] = field(default_factory=dict)
    variants: dict[tuple[str, ...], int] = field(default_factory=dict)
    process_tree: Any = None
    petri_net: Any = None
    initial_marking: Any = None
    final_marking: Any = None
    noise_threshold: float = 0.2
    metrics: dict[str, Any] = field(default_factory=dict)
    algorithms: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def model_discovered(self) -> bool:
        return self.petri_net is not None


def discover(df: pd.DataFrame, *, noise_threshold: float = 0.2, conformance: bool = True) -> DiscoveryResult:
    """Run DFG, performance DFG, variants, Inductive Miner (process tree + Petri net) and token replay."""
    pm4py = import_pm4py()
    diag = diagnose(df)
    result = DiscoveryResult(diagnostics=diag, noise_threshold=noise_threshold)
    if not diag.suitable:
        result.errors.append("discovery not run: " + "; ".join(diag.reasons))
        logger.warning("%s", result.errors[-1])
        return result

    def timed(name: str, params: dict[str, Any], func: Any) -> Any:
        started = time.perf_counter()
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                value = func()
        except Exception as exc:  # recorded, never hidden
            result.algorithms.append({"algorithm": name, "parameters": params, "status": "failed",
                                      "error": f"{type(exc).__name__}: {exc}"})
            result.errors.append(f"{name} failed: {type(exc).__name__}: {exc}")
            logger.error("pm4py %s failed: %s", name, exc)
            return None
        result.algorithms.append({"algorithm": name, "parameters": params, "status": "success",
                                  "seconds": round(time.perf_counter() - started, 3)})
        return value

    dfg = timed("pm4py.discover_dfg (directly-follows graph, frequency)", {}, lambda: pm4py.discover_dfg(df))
    if dfg:
        graph, starts, ends = dfg
        result.dfg = {(str(a), str(b)): int(n) for (a, b), n in graph.items()}
        result.start_activities = {str(k): int(v) for k, v in starts.items()}
        result.end_activities = {str(k): int(v) for k, v in ends.items()}
    perf = timed("pm4py.discover_performance_dfg (directly-follows graph, performance)", {},
                 lambda: pm4py.discover_performance_dfg(df))
    if perf:
        result.performance_dfg = {(str(a), str(b)): {k: float(v) for k, v in stats.items()}
                                  for (a, b), stats in perf[0].items()}
    variants = timed("pm4py.get_variants", {}, lambda: pm4py.get_variants(df))
    if variants:
        result.variants = {tuple(str(a) for a in k): int(v if isinstance(v, int) else len(v))
                           for k, v in variants.items()}
    params = {"noise_threshold": noise_threshold}
    tree = timed("pm4py.discover_process_tree_inductive (Inductive Miner)", params,
                 lambda: pm4py.discover_process_tree_inductive(df, noise_threshold=noise_threshold))
    if tree is not None:
        result.process_tree = tree
        net = timed("pm4py.convert_to_petri_net (process tree -> Petri net)", {},
                    lambda: pm4py.convert_to_petri_net(tree))
        if net is not None:
            result.petri_net, result.initial_marking, result.final_marking = net
    if result.petri_net is not None:
        n = result.petri_net
        result.metrics.update({"petri_net_places": len(n.places), "petri_net_transitions": len(n.transitions),
                               "petri_net_arcs": len(n.arcs),
                               "petri_net_visible_transitions": sum(1 for t in n.transitions if t.label)})
        if conformance:
            fit = timed("pm4py.fitness_token_based_replay", {}, lambda: pm4py.fitness_token_based_replay(
                df, result.petri_net, result.initial_marking, result.final_marking))
            if fit:
                result.metrics["tbr_log_fitness"] = round(float(fit["log_fitness"]), 4)
                result.metrics["tbr_share_fitting_traces"] = round(float(fit["perc_fit_traces"]) / 100, 4)
            prec = timed("pm4py.precision_token_based_replay", {}, lambda: pm4py.precision_token_based_replay(
                df, result.petri_net, result.initial_marking, result.final_marking))
            if prec is not None:
                result.metrics["tbr_precision"] = round(float(prec), 4)
    return result


# ---------------------------------------------------------------------------
# Process maps
# ---------------------------------------------------------------------------
def main_paths(dfg: dict[tuple[str, str], int], min_share: float, cases: int) -> dict[tuple[str, str], int]:
    """Edges observed in at least ``min_share`` of the cases' transitions (a readability filter, documented)."""
    threshold = max(1, int(round(min_share * cases)))
    return {edge: n for edge, n in dfg.items() if n >= threshold}


def write_process_maps(result: DiscoveryResult, df: pd.DataFrame, out_dir: Path, *,
                       main_path_share: float = 0.02) -> dict[str, Any]:
    """Render pm4py's visualisations (PNG + SVG with Graphviz) and always write their DOT sources."""
    import_pm4py()  # fails with an install hint when pm4py is missing
    from pm4py.visualization.dfg import visualizer as dfg_visualizer  # noqa: PLC0415
    from pm4py.visualization.petri_net import visualizer as pn_visualizer  # noqa: PLC0415
    from pm4py.visualization.process_tree import visualizer as pt_visualizer  # noqa: PLC0415

    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = graphviz_available()
    files: list[str] = []
    notes: list[str] = []
    if not result.dfg:
        return {"renderer": None, "files": files, "notes": ["no DFG discovered; no process maps written"]}

    cases = result.diagnostics.cases
    main = main_paths(result.dfg, main_path_share, cases)
    sa, ea = result.start_activities, result.end_activities
    act_counts = {str(k): int(v) for k, v in df[ACTIVITY_KEY].value_counts().items()}
    perf_median = {edge: stats.get("median", 0.0) for edge, stats in result.performance_dfg.items()}

    def dfg_gviz(graph: dict[tuple[str, str], Any], variant: Any, title: str) -> Any:
        nodes = {a for edge in graph for a in edge} | set(sa) | set(ea)
        if graph is not result.dfg:  # filtered graph: keep only nodes that still have an edge
            nodes = {a for edge in graph for a in edge}
        params = {"start_activities": {a: n for a, n in sa.items() if a in nodes},
                  "end_activities": {a: n for a, n in ea.items() if a in nodes},
                  "format": "png", "rankdir": "TB", "graph_title": title}
        if variant is dfg_visualizer.Variants.PERFORMANCE:
            params["aggregation_measure"] = "median"
        with contextlib.redirect_stdout(io.StringIO()):
            return dfg_visualizer.apply(graph, variant=variant, parameters=params,
                                        activities_count={a: n for a, n in act_counts.items() if a in nodes})

    specs: list[tuple[str, Any]] = []
    specs.append(("process_map_dfg_frequency", lambda: dfg_gviz(
        result.dfg, dfg_visualizer.Variants.FREQUENCY, "Directly-follows graph (all observed transitions)")))
    specs.append(("process_map_dfg_main_paths", lambda: dfg_gviz(
        main, dfg_visualizer.Variants.FREQUENCY,
        f"Directly-follows graph, transitions in >= {main_path_share:.0%} of cases")))
    if perf_median:
        specs.append(("process_map_dfg_performance_median", lambda: dfg_gviz(
            {e: v for e, v in perf_median.items() if e in main}, dfg_visualizer.Variants.PERFORMANCE,
            "Median elapsed time between directly-following events (main paths)")))
    if result.process_tree is not None:
        specs.append(("process_model_inductive_process_tree",
                      lambda: pt_visualizer.apply(result.process_tree, parameters={"format": "png"})))
    if result.petri_net is not None:
        specs.append(("process_model_inductive_petri_net", lambda: pn_visualizer.apply(
            result.petri_net, result.initial_marking, result.final_marking, parameters={"format": "png"})))

    for name, make in specs:
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                gviz = make()
            dot_path = out_dir / f"{name}.dot"
            dot_path.write_text(gviz.source, encoding="utf-8", newline="\n")
            files.append(dot_path.name)
            if rendered:
                for fmt in ("png", "svg"):
                    gviz.format = fmt
                    target = out_dir / f"{name}.{fmt}"
                    target.write_bytes(gviz.pipe(format=fmt))
                    files.append(target.name)
        except Exception as exc:  # noqa: BLE001 - one failed map must not stop the others
            notes.append(f"{name}: {type(exc).__name__}: {exc}")
            logger.error("process map %s failed: %s", name, exc)
    if not rendered:
        notes.append("Graphviz 'dot' not found on PATH: wrote the pm4py Graphviz sources (.dot) only. Install "
                     "Graphviz (Windows: winget install graphviz, or https://graphviz.org/download/) to get PNG/SVG.")
    return {"renderer": "graphviz" if rendered else None, "main_path_min_share": main_path_share,
            "main_path_edges": len(main), "files": sorted(files), "notes": notes}
