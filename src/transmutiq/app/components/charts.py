"""Plotly chart builders. Each takes real data and returns ``None`` for empty input (no invented points)."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components.layout import display_frame, empty_state

T = theme.PLOTLY_TEMPLATE


def show(fig: go.Figure | None, empty_message: str = "No data available for this chart.") -> None:
    if fig is None:
        empty_state(empty_message)
        return
    st.plotly_chart(fig, config={"displaylogo": False, "responsive": True})


def _df(df: pd.DataFrame | None) -> pd.DataFrame | None:
    if df is None or df.empty:
        return None
    return display_frame(df)


def bar(df: pd.DataFrame | None, x: str, y: str, *, title: str, color: str | None = None,
        orientation: str = "v", color_map: dict[str, str] | None = None, labels: dict[str, str] | None = None,
        barmode: str = "relative", height: int = 360, hover: list[str] | None = None,
        text: str | None = None) -> go.Figure | None:
    d = _df(df)
    if d is None:
        return None
    fig = px.bar(d, x=x, y=y, color=color, orientation=orientation, title=title, template=T, height=height,
                 color_discrete_map=color_map or {}, labels=labels or {}, barmode=barmode, hover_data=hover,
                 text=text)
    if orientation == "h":
        fig.update_layout(yaxis={"categoryorder": "total ascending"})
    if not color:
        fig.update_traces(marker_color=theme.BLUE)
    return fig


def line(df: pd.DataFrame | None, x: str, y: str | list[str], *, title: str, color: str | None = None,
         labels: dict[str, str] | None = None, height: int = 340, markers: bool = True,
         color_map: dict[str, str] | None = None) -> go.Figure | None:
    d = _df(df)
    if d is None:
        return None
    return px.line(d, x=x, y=y, color=color, title=title, template=T, height=height, labels=labels or {},
                   markers=markers, color_discrete_map=color_map or {})


def donut(df: pd.DataFrame | None, names: str, values: str, *, title: str, color_map: dict[str, str] | None = None,
          height: int = 340) -> go.Figure | None:
    d = _df(df)
    if d is None:
        return None
    fig = px.pie(d, names=names, values=values, title=title, hole=0.55, template=T, height=height,
                 color=names, color_discrete_map=color_map or {})
    fig.update_traces(textposition="inside", textinfo="percent", insidetextorientation="horizontal",
                      hovertemplate="%{label}: %{value} (%{percent})<extra></extra>")
    fig.update_layout(showlegend=True, legend={"orientation": "v", "x": 1.0, "xanchor": "left", "y": 0.5,
                                               "yanchor": "middle"}, margin={"t": 60})
    return fig


def histogram(df: pd.DataFrame | None, x: str, *, title: str, nbins: int = 30, color: str | None = None,
              labels: dict[str, str] | None = None, height: int = 340,
              color_map: dict[str, str] | None = None) -> go.Figure | None:
    d = _df(df)
    if d is None:
        return None
    fig = px.histogram(d, x=x, nbins=nbins, color=color, title=title, template=T, height=height,
                       labels=labels or {}, color_discrete_map=color_map or {})
    if not color:
        fig.update_traces(marker_color=theme.BLUE)
    return fig


def box(df: pd.DataFrame | None, x: str, y: str, *, title: str, labels: dict[str, str] | None = None,
        height: int = 380, log_y: bool = False) -> go.Figure | None:
    d = _df(df)
    if d is None:
        return None
    fig = px.box(d, x=x, y=y, title=title, template=T, height=height, labels=labels or {}, log_y=log_y,
                 points=False)
    fig.update_traces(marker_color=theme.BLUE)
    return fig


def before_after(rows: list[dict[str, Any]], *, title: str, unit: str, height: int = 360) -> go.Figure | None:
    """rows: [{"item": str, "Baseline (manual)": float, "TransmutIQ-assisted": float}]"""
    if not rows:
        return None
    d = pd.DataFrame(rows).melt(id_vars="item", var_name="scenario", value_name="value")
    fig = px.bar(d, x="item", y="value", color="scenario", barmode="group", title=title, template=T,
                 height=height, color_discrete_map=theme.SCENARIO_COLORS, labels={"value": unit, "item": ""})
    return fig


def waterfall(steps: list[tuple[str, float]], *, title: str, unit: str, height: int = 380) -> go.Figure | None:
    if not steps:
        return None
    names, values = zip(*steps, strict=True)
    measure = ["absolute"] + ["relative"] * (len(steps) - 2) + ["total"]
    fig = go.Figure(go.Waterfall(x=list(names), y=list(values), measure=measure, connector={"line": {"color": "#CBD5E1"}},
                                 increasing={"marker": {"color": theme.GREEN}},
                                 decreasing={"marker": {"color": theme.RED}},
                                 totals={"marker": {"color": theme.BLUE}}))
    fig.update_layout(title=title, template=T, height=height, yaxis_title=unit, showlegend=False)
    return fig
