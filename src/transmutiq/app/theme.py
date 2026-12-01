"""Visual identity of the TransmutIQ application: colours, CSS and the Plotly template.

Enterprise SaaS look: neutral background, dark navy sidebar, one blue accent, green / amber / red reserved for
positive outcomes, warnings and critical exceptions. Only Streamlit-supported styling (``st.markdown`` CSS).
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

NAVY = "#14213D"
NAVY_2 = "#1F2E4D"
BLUE = "#2563EB"
BLUE_LIGHT = "#93B4F5"
GREEN = "#16A34A"
AMBER = "#D97706"
RED = "#DC2626"
GREY = "#6B7280"
GREY_LIGHT = "#CBD5E1"
TEXT = "#1F2937"
BG = "#F5F7FA"

#: Categorical palette (blue first; status colours are used explicitly, never by position).
PALETTE = [BLUE, "#0EA5E9", "#6366F1", "#14B8A6", "#64748B", "#A855F7", "#F59E0B", "#84CC16"]
DECISION_COLORS = {"APPROVE_SIMULATED": GREEN, "FLAG_FOR_REVIEW": AMBER, "ESCALATE_TO_HUMAN": RED,
                   "REJECT_SIMULATED": "#7F1D1D", "NOT_ASSESSED": GREY}
SCENARIO_COLORS = {"Baseline (manual)": GREY, "TransmutIQ-assisted": BLUE}

CSS = f"""
<style>
:root {{ --tq-navy: {NAVY}; --tq-blue: {BLUE}; }}
section[data-testid="stSidebar"] {{ background-color: {NAVY}; }}
section[data-testid="stSidebar"] * {{ color: #E5E7EB; }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] span {{ color: #E5E7EB !important; }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"][aria-current="page"] {{
    background-color: {NAVY_2}; border-left: 3px solid {BLUE}; }}
section[data-testid="stSidebar"] [data-testid="stNavSectionHeader"] {{ color: #94A3B8 !important;
    text-transform: uppercase; letter-spacing: .06em; font-size: .72rem; }}
section[data-testid="stSidebar"] input, section[data-testid="stSidebar"] textarea,
section[data-testid="stSidebar"] [data-baseweb="select"] * {{ color: {TEXT} !important; }}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] button {{ background-color: transparent !important;
    border: 1px solid #64748B !important; }}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] button:hover {{ border-color: #E5E7EB !important; }}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] button p {{ color: #E5E7EB !important; }}
.block-container {{ padding-top: 1.6rem; max-width: 1400px; }}
.tq-brand {{ padding: .2rem 0 .8rem 0; border-bottom: 1px solid #2B3B5C; margin-bottom: .6rem; }}
.tq-brand .name {{ font-size: 1.35rem; font-weight: 700; color: #FFFFFF; letter-spacing: .01em; }}
.tq-brand .sub {{ font-size: .78rem; color: #94A3B8; }}
.tq-brand .company {{ font-size: .8rem; color: #CBD5E1; margin-top: .35rem; }}
.tq-header {{ display: flex; justify-content: space-between; align-items: flex-end;
    border-bottom: 1px solid #E2E8F0; padding-bottom: .55rem; margin-bottom: 1rem; }}
.tq-header .eyebrow {{ font-size: .75rem; color: {GREY}; text-transform: uppercase; letter-spacing: .08em; }}
.tq-header h1 {{ font-size: 1.65rem; margin: 0; padding: 0; color: {TEXT}; font-weight: 700; }}
.tq-header .desc {{ color: {GREY}; font-size: .9rem; margin-top: .15rem; }}
.tq-header .meta {{ text-align: right; font-size: .78rem; color: {GREY}; }}
.tq-card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: .85rem 1rem;
    border-left: 4px solid {BLUE}; min-height: 104px; }}
.tq-card.good {{ border-left-color: {GREEN}; }} .tq-card.warn {{ border-left-color: {AMBER}; }}
.tq-card.bad {{ border-left-color: {RED}; }} .tq-card.neutral {{ border-left-color: {GREY_LIGHT}; }}
.tq-card .label {{ font-size: .78rem; color: {GREY}; text-transform: uppercase; letter-spacing: .04em; }}
.tq-card .value {{ font-size: 1.55rem; font-weight: 700; color: {TEXT}; margin: .15rem 0; }}
.tq-card .note {{ font-size: .76rem; color: {GREY}; }}
.tq-badge {{ display: inline-block; padding: .05rem .45rem; border-radius: 999px; font-size: .68rem;
    font-weight: 600; letter-spacing: .02em; vertical-align: middle; }}
.tq-badge.measured {{ background: #DBEAFE; color: #1E40AF; }}
.tq-badge.estimated {{ background: #FEF3C7; color: #92400E; }}
.tq-badge.derived {{ background: #E0E7FF; color: #3730A3; }}
.tq-badge.simulated {{ background: #FEE2E2; color: #991B1B; }}
.tq-badge.ok {{ background: #DCFCE7; color: #166534; }}
.tq-section {{ font-size: 1.05rem; font-weight: 650; color: {TEXT}; margin: 1.1rem 0 .4rem 0; }}
.tq-summary {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 1rem 1.2rem; }}
.tq-footer {{ color: {GREY}; font-size: .75rem; border-top: 1px solid #E2E8F0; margin-top: 2rem;
    padding-top: .6rem; }}
</style>
"""


def plotly_template() -> go.layout.Template:
    t = go.layout.Template()
    t.layout = go.Layout(
        font={"family": "Inter, Segoe UI, Helvetica, Arial, sans-serif", "size": 12, "color": TEXT},
        colorway=PALETTE, paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF",
        margin={"l": 10, "r": 10, "t": 86, "b": 10},
        title={"font": {"size": 14}, "x": 0.01, "xanchor": "left", "y": 0.97, "yref": "container", "yanchor": "top"},
        xaxis={"gridcolor": "#EEF2F7", "zeroline": False, "linecolor": "#CBD5E1"},
        yaxis={"gridcolor": "#EEF2F7", "zeroline": False, "linecolor": "#CBD5E1"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0, "title": {"text": ""}},
        hoverlabel={"bgcolor": "#FFFFFF", "font": {"color": TEXT}})
    return t


pio.templates["transmutiq"] = plotly_template()
PLOTLY_TEMPLATE = "transmutiq"
