"""Application context and caching.

The settings and the warehouse handle come from the existing configuration (``.env`` / environment, e.g.
``DUCKDB_PATH``). Query results are cached per database file modification time, so an action that writes to the
warehouse (agent re-run, review, saved simulation) is visible on the next rerun without stale data.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from transmutiq.app.services.data_service import DataUnavailable, Warehouse
from transmutiq.config.settings import Settings, get_settings


@dataclass
class AppContext:
    settings: Settings
    warehouse: Warehouse

    @property
    def db_path(self) -> Path:
        return self.warehouse.db_path

    @property
    def project_root(self) -> Path:
        return self.settings.project_root


def context() -> AppContext:
    settings = get_settings()
    return AppContext(settings, Warehouse(settings.database_path, settings.protected_dirs))


@st.cache_data(show_spinner=False, max_entries=256)
def _cached(db_path: str, mtime: float, name: str, params: tuple[tuple[str, Any], ...]) -> pd.DataFrame | None:
    try:
        return Warehouse(Path(db_path)).query(name, **dict(params))
    except DataUnavailable:
        return None


def q(ctx: AppContext, name: str, **params: Any) -> pd.DataFrame | None:
    """Cached query; ``None`` means the table is missing (pages show an empty state)."""
    if not ctx.warehouse.exists:
        return None
    return _cached(str(ctx.db_path), ctx.warehouse.modified, name, tuple(sorted(params.items())))


def clear_caches() -> None:
    _cached.clear()
