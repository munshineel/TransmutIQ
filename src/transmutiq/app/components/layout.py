"""Shared layout elements: page header, KPI cards, basis badges, section titles, empty states, tables."""

from __future__ import annotations

import html
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import pandas as pd
import streamlit as st

BASIS_LABEL = {"measured": "Measured", "estimated": "Estimate", "derived": "Derived", "simulated": "Simulated",
               "ok": "OK"}


def badge(kind: str, text: str | None = None) -> str:
    kind = kind if kind in BASIS_LABEL else "derived"
    return f'<span class="tq-badge {kind}">{html.escape(text or BASIS_LABEL[kind])}</span>'


def page_header(title: str, description: str, *, eyebrow: str = "TransmutIQ", meta: str | None = None) -> None:
    st.markdown(
        f'<div class="tq-header"><div><div class="eyebrow">{html.escape(eyebrow)}</div>'
        f'<h1>{html.escape(title)}</h1><div class="desc">{html.escape(description)}</div></div>'
        f'<div class="meta">{html.escape(meta or "")}</div></div>', unsafe_allow_html=True)


def section(title: str, help_text: str | None = None) -> None:
    st.markdown(f'<div class="tq-section">{html.escape(title)}</div>', unsafe_allow_html=True)
    if help_text:
        st.caption(help_text)


def fmt_number(value: Any, decimals: int = 0, unit: str = "") -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    text = f"{v:,.{decimals}f}"
    return f"{text} {unit}".strip()


def fmt_money(value: Any, currency: str = "EUR", decimals: int = 0) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    v = float(value)
    sign = "−" if v < 0 else ""
    return f"{sign}{currency} {abs(v):,.{decimals}f}"


def kpi_card(label: str, value: str, *, note: str = "", basis: str | None = None, tone: str = "") -> None:
    b = f" {badge(basis)}" if basis else ""
    st.markdown(
        f'<div class="tq-card {tone}"><div class="label">{html.escape(label)}{b}</div>'
        f'<div class="value">{html.escape(value)}</div><div class="note">{html.escape(note)}</div></div>',
        unsafe_allow_html=True)


def kpi_row(cards: Sequence[dict[str, Any]], columns: int | None = None) -> None:
    cols = st.columns(columns or len(cards))
    for col, card in zip(cols, cards, strict=False):
        with col:
            kpi_card(**card)


def empty_state(message: str, hint: str | None = None) -> None:
    st.info(message + (f"\n\n{hint}" if hint else ""))


def basis_legend() -> None:
    st.markdown(
        f"{badge('measured')} counted from operational records &nbsp; {badge('estimated')} depends on documented "
        f"assumptions &nbsp; {badge('derived')} arithmetic of measured data and assumptions &nbsp; "
        f"{badge('simulated')} simulated agent decision (no real approval or payment)", unsafe_allow_html=True)


def display_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Decimal columns -> float for display (exact values stay in downloads)."""
    out = df.copy()
    for c in out.columns:
        if out[c].map(lambda v: isinstance(v, Decimal)).any():
            out[c] = out[c].map(lambda v: float(v) if isinstance(v, Decimal) else v)
    return out


def table(df: pd.DataFrame, *, height: int | None = None, column_config: dict | None = None) -> None:
    if df is None or df.empty:
        empty_state("No rows to show.")
        return
    kwargs: dict[str, Any] = {"hide_index": True}
    if height:
        kwargs["height"] = height
    if column_config:
        kwargs["column_config"] = column_config
    st.dataframe(display_frame(df), **kwargs)


def footer() -> None:
    st.markdown('<div class="tq-footer">TransmutIQ · fictional NordWerk GmbH · all data synthetic · agent decisions '
                'are simulated: nothing is paid, approved or sent.</div>', unsafe_allow_html=True)
