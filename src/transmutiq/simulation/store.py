"""Append-only persistence of simulation runs (DuckDB schema ``simulation`` and JSON exports).

A run is saved only on an explicit action (``save_simulation`` / the "Save simulation run" button / the CLI
without ``--no-save``). Saving never updates or deletes an earlier run: a run ID that already exists is refused.
Tables: ``simulation_runs`` (metadata: ID, timestamp, source, population, configuration, assumptions,
methodology, dataset fingerprint), ``simulation_metrics``, ``simulation_components``, ``simulation_monthly`` and
``simulation_invoice_results``. Only constant SQL with bound parameters is used.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from transmutiq.config.data_access import assert_operational_path
from transmutiq.simulation.config import SimulationConfig
from transmutiq.simulation.engine import SimulationResult

SCHEMA = "simulation"

DDL = [
    "CREATE SCHEMA IF NOT EXISTS simulation",
    """CREATE TABLE IF NOT EXISTS simulation.simulation_runs (
        simulation_id VARCHAR PRIMARY KEY, executed_at TIMESTAMP, name VARCHAR, methodology_version VARCHAR,
        config_hash VARCHAR, config_json VARCHAR, dataset_fingerprint VARCHAR, source VARCHAR,
        invoice_population INTEGER, months_observed INTEGER, agent_run_id VARCHAR, metrics_signature VARCHAR,
        notes VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS simulation.simulation_metrics (
        simulation_id VARCHAR, metric_key VARCHAR, label VARCHAR, scenario VARCHAR, value DOUBLE, unit VARCHAR,
        basis VARCHAR, formula VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS simulation.simulation_components (
        simulation_id VARCHAR, component VARCHAR, label VARCHAR, baseline_hours DOUBLE, assisted_hours DOUBLE,
        hours_saved DOUBLE)""",
    """CREATE TABLE IF NOT EXISTS simulation.simulation_monthly (
        simulation_id VARCHAR, month VARCHAR, invoices INTEGER, baseline_hours DOUBLE, assisted_hours DOUBLE)""",
    """CREATE TABLE IF NOT EXISTS simulation.simulation_invoice_results (
        simulation_id VARCHAR, invoice_id VARCHAR, month VARCHAR, invoice_format VARCHAR, decision VARCHAR,
        baseline_minutes DOUBLE, assisted_minutes DOUBLE, touchless_baseline BOOLEAN, touchless_assisted BOOLEAN,
        baseline_cycle_hours DOUBLE, assisted_cycle_hours DOUBLE, downstream_problem BOOLEAN,
        problem_stopped_before_payment BOOLEAN)""",
]

INSERT_RUN = ("INSERT INTO simulation.simulation_runs VALUES "
              "($id, $at, $name, $mv, $ch, $cj, $fp, $src, $pop, $months, $agent, $sig, $notes)")
INSERT_METRIC = "INSERT INTO simulation.simulation_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
INSERT_COMPONENT = "INSERT INTO simulation.simulation_components VALUES (?, ?, ?, ?, ?, ?)"
INSERT_MONTHLY = "INSERT INTO simulation.simulation_monthly VALUES (?, ?, ?, ?, ?)"
INSERT_INVOICE = "INSERT INTO simulation.simulation_invoice_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"


class SimulationStoreError(RuntimeError):
    pass


def save_simulation(db_path: Path, result: SimulationResult, *, protected_dirs: tuple[Path, ...] = (),
                    export_dir: Path | None = None) -> Path | None:
    """Persist ``result`` (append-only). Returns the JSON export path if ``export_dir`` is given."""
    assert_operational_path(Path(db_path), protected_dirs)
    con = duckdb.connect(str(db_path))
    try:
        for stmt in DDL:
            con.execute(stmt)
        exists = con.execute("SELECT count(*) FROM simulation.simulation_runs WHERE simulation_id = ?",
                             [result.simulation_id]).fetchone()[0]
        if exists:
            raise SimulationStoreError(f"{result.simulation_id} already exists; historical runs are never overwritten")
        con.execute("BEGIN TRANSACTION")
        con.execute(INSERT_RUN, {
            "id": result.simulation_id, "at": result.executed_at, "name": result.config.name,
            "mv": result.config.methodology_version, "ch": result.config.config_hash(),
            "cj": result.config.model_dump_json(), "fp": result.dataset_fingerprint, "src": result.source,
            "pop": result.invoice_population, "months": result.months_observed, "agent": result.agent_run_id,
            "sig": result.metrics_signature(), "notes": json.dumps(result.notes, ensure_ascii=False)})
        con.executemany(INSERT_METRIC, [[result.simulation_id, m.key, m.label, m.scenario, m.value, m.unit, m.basis,
                                         m.formula] for m in result.metrics])
        con.executemany(INSERT_COMPONENT, [[result.simulation_id, c["component"], c["label"], c["baseline_hours"],
                                            c["assisted_hours"], c["hours_saved"]] for c in result.components])
        if result.monthly:
            con.executemany(INSERT_MONTHLY, [[result.simulation_id, r["month"], r["invoices"], r["baseline_hours"],
                                              r["assisted_hours"]] for r in result.monthly])
        if result.invoice_results:
            con.executemany(INSERT_INVOICE, [[
                result.simulation_id, r["invoice_id"], r["month"], r["invoice_format"], r["decision"],
                r["baseline_minutes"], r["assisted_minutes"], r["touchless_baseline"], r["touchless_assisted"],
                r["baseline_cycle_hours"], r["assisted_cycle_hours"], r["downstream_problem"],
                r["problem_stopped_before_payment"]] for r in result.invoice_results])
        con.execute("COMMIT")
    except duckdb.Error:
        try:
            con.execute("ROLLBACK")
        except duckdb.Error:
            pass
        raise
    finally:
        con.close()
    if export_dir is None:
        return None
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / f"{result.simulation_id}.json"
    path.write_text(json.dumps(result_to_dict(result), indent=2, ensure_ascii=False, default=str) + "\n",
                    encoding="utf-8")
    return path


def result_to_dict(result: SimulationResult) -> dict[str, Any]:
    return {
        "simulation_id": result.simulation_id, "executed_at": result.executed_at.isoformat(),
        "notice": "Synthetic data of the fictional NordWerk GmbH; estimates depend on documented assumptions.",
        "source": result.source, "dataset_fingerprint": result.dataset_fingerprint,
        "invoice_population": result.invoice_population, "months_observed": result.months_observed,
        "agent_run_id": result.agent_run_id, "methodology_version": result.config.methodology_version,
        "config_hash": result.config.config_hash(), "metrics_signature": result.metrics_signature(),
        "configuration": result.config.model_dump(mode="json"),
        "metrics": [m.as_dict() for m in result.metrics], "components": result.components,
        "monthly": result.monthly, "notes": result.notes,
    }


def list_runs(db_path: Path) -> pd.DataFrame:
    """Saved runs, newest first (empty frame if none were saved yet)."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        have = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'simulation' "
                           "AND table_name = 'simulation_runs'").fetchone()[0]
        if not have:
            return pd.DataFrame(columns=["simulation_id", "executed_at", "name", "config_hash", "metrics_signature"])
        return con.execute("SELECT simulation_id, executed_at, name, methodology_version, config_hash, "
                           "dataset_fingerprint, invoice_population, metrics_signature FROM "
                           "simulation.simulation_runs ORDER BY executed_at DESC, simulation_id DESC").df()
    finally:
        con.close()


def load_run_metrics(db_path: Path, simulation_id: str) -> pd.DataFrame:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute("SELECT metric_key, label, scenario, value, unit, basis, formula FROM "
                           "simulation.simulation_metrics WHERE simulation_id = ? ORDER BY rowid",
                           [simulation_id]).df()
    finally:
        con.close()


def load_run_config(db_path: Path, simulation_id: str) -> SimulationConfig | None:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        row = con.execute("SELECT config_json FROM simulation.simulation_runs WHERE simulation_id = ?",
                          [simulation_id]).fetchone()
    finally:
        con.close()
    return SimulationConfig.model_validate_json(row[0]) if row else None
