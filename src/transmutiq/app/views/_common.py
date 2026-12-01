"""Helpers shared by the page modules."""

from __future__ import annotations

import streamlit as st

from transmutiq.app.services import simulation_service as sim
from transmutiq.app.state import AppContext
from transmutiq.simulation.config import SimulationConfig
from transmutiq.simulation.engine import SimulationResult
from transmutiq.simulation.inputs import SimulationInputError, SimulationInputs


@st.cache_data(show_spinner=False, max_entries=4)
def _inputs(db_path: str, mtime: float) -> SimulationInputs:
    from pathlib import Path  # noqa: PLC0415

    from transmutiq.config.settings import get_settings  # noqa: PLC0415

    return sim.inputs(Path(db_path), get_settings())


def simulation_inputs(ctx: AppContext) -> SimulationInputs | None:
    try:
        return _inputs(str(ctx.db_path), ctx.warehouse.modified)
    except SimulationInputError as exc:
        st.session_state["simulation_input_error"] = str(exc)
        return None


@st.cache_data(show_spinner=False, max_entries=32)
def _result(db_path: str, mtime: float, cfg_json: str) -> SimulationResult:
    from pathlib import Path  # noqa: PLC0415

    from transmutiq.config.settings import get_settings  # noqa: PLC0415

    inputs = sim.inputs(Path(db_path), get_settings())
    return sim.compute(inputs, SimulationConfig.model_validate_json(cfg_json))


def simulation_result(ctx: AppContext, cfg: SimulationConfig) -> SimulationResult | None:
    """Deterministic result for ``cfg`` (cached by configuration and database version)."""
    try:
        return _result(str(ctx.db_path), ctx.warehouse.modified, cfg.model_dump_json())
    except SimulationInputError as exc:
        st.session_state["simulation_input_error"] = str(exc)
        return None


def default_simulation(ctx: AppContext) -> SimulationResult | None:
    return simulation_result(ctx, sim.default_config())
