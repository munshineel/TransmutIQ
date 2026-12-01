"""Business-impact simulation for the application: load measured inputs once, recompute on assumption changes,
save runs only on an explicit user action (append-only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from transmutiq.config.settings import Settings
from transmutiq.simulation.config import SimulationConfig, default_config
from transmutiq.simulation.engine import SimulationResult, run_simulation
from transmutiq.simulation.inputs import SimulationInputError, SimulationInputs, load_inputs
from transmutiq.simulation.store import list_runs, load_run_metrics, save_simulation

__all__ = ["SimulationInputError", "compute", "config_with", "default_config", "inputs", "metrics_frame",
           "runs", "run_metrics", "save"]


def inputs(db_path: Path, settings: Settings) -> SimulationInputs:
    return load_inputs(db_path, settings.protected_dirs)


def compute(sim_inputs: SimulationInputs, cfg: SimulationConfig) -> SimulationResult:
    return run_simulation(sim_inputs, cfg)


def config_with(base: SimulationConfig, changes: dict[str, dict[str, Any] | Any]) -> SimulationConfig:
    """A validated copy of ``base`` with nested changes, e.g. ``{"assisted": {"chatbot_deflection_share": .3}}``."""
    data = base.model_dump()
    for key, value in changes.items():
        if isinstance(value, dict):
            data[key] = {**data[key], **value}
        else:
            data[key] = value
    return SimulationConfig.model_validate(data)


def metrics_frame(result: SimulationResult) -> pd.DataFrame:
    return pd.DataFrame([m.as_dict() for m in result.metrics])


def save(db_path: Path, result: SimulationResult, settings: Settings) -> Path | None:
    return save_simulation(db_path, result, protected_dirs=settings.protected_dirs,
                           export_dir=settings.exports_dir / "simulation")


def runs(db_path: Path) -> pd.DataFrame:
    return list_runs(db_path)


def run_metrics(db_path: Path, simulation_id: str) -> pd.DataFrame:
    return load_run_metrics(db_path, simulation_id)
