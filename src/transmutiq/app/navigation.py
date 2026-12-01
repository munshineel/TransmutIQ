"""Sidebar navigation, company identity and system status shared by all pages."""

from __future__ import annotations

import html
from collections.abc import Callable
from pathlib import Path

import streamlit as st

from transmutiq.app import theme
from transmutiq.app.state import AppContext, context

#: (section, title, icon, url path, module name). Order = sidebar order.
PAGES: list[tuple[str, str, str, str, str]] = [
    ("Overview", "Executive Overview", "📊", "overview", "executive_overview"),
    ("Discover & prioritise", "Process Discovery", "🔎", "process-discovery", "process_discovery"),
    ("Discover & prioritise", "Automation Opportunities", "🎯", "automation-opportunities", "automation_opportunities"),
    ("Automate", "Invoice Intelligence", "📄", "invoice-intelligence", "invoice_intelligence"),
    ("Automate", "AI Exception Agent", "🛡️", "exception-agent", "exception_agent"),
    ("Automate", "Invoice Chatbot", "💬", "invoice-chatbot", "invoice_chatbot"),
    ("Measure", "Business Impact", "📈", "business-impact", "business_impact"),
    ("Measure", "Data Platform", "🗄️", "data-platform", "data_platform"),
]


def _page_function(module_name: str, title: str) -> Callable[[], None]:
    def page() -> None:
        import importlib  # noqa: PLC0415

        module = importlib.import_module(f"transmutiq.app.views.{module_name}")
        ctx = context()
        if not ctx.warehouse.exists and module_name not in ("data_platform",):
            from transmutiq.app.components.layout import page_header  # noqa: PLC0415

            page_header(title, "The DuckDB warehouse has not been built yet.")
            st.error(f"Database not found: `{ctx.db_path}`. Build it offline with:\n\n"
                     "```\npython scripts/run_data_pipeline.py --full-refresh\npython scripts/run_process_discovery.py "
                     "--mock\npython scripts/run_prioritization.py\npython scripts/process_invoice_documents.py\n"
                     "python scripts/run_exception_agent.py run --full-refresh\n```")
            return
        module.render(ctx)

    page.__name__ = f"page_{module_name}"
    return page


ASSETS = Path(__file__).resolve().parent / "assets"


def sidebar_identity(ctx: AppContext) -> None:
    st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))


def sidebar_status(ctx: AppContext) -> None:
    s = ctx.settings
    with st.sidebar:
        st.markdown('<div class="tq-brand"><div class="company">🏭 <b>NordWerk GmbH</b> · fictional manufacturer, '
                    'Bremen</div><div class="sub">Accounts Payable · synthetic data</div></div>', unsafe_allow_html=True)
        db_ok = ctx.warehouse.exists
        st.markdown(
            f"<div style='font-size:.75rem;line-height:1.5'>"
            f"<b>Warehouse</b>: {'connected' if db_ok else 'not built'}<br>"
            f"<b>Database</b>: {html.escape(ctx.db_path.name)}<br>"
            f"<b>LLM</b>: {html.escape(llm_status_label(s))}<br>"
            f"<b>Data</b>: synthetic · read-only views<br>"
            f"<b>Decisions</b>: simulated only · no payments, no e-mails sent<br>"
            f"<b>Databricks</b>: prepared, not connected<br>"
            f"<b>Power BI</b>: file export only<br></div>", unsafe_allow_html=True)


def llm_status_label(settings: object) -> str:
    """Effective LLM mode as shown to the user (mock vs real Groq), never the key itself."""
    mode = getattr(settings, "effective_llm_mode", None)
    value = getattr(mode, "value", str(mode or "mock"))
    if value == "groq":
        return "Groq live (key configured) · chatbot LLM default off"
    return "deterministic mock (offline) · no Groq calls"


def run() -> None:
    st.markdown(theme.CSS, unsafe_allow_html=True)
    ctx = context()
    sidebar_identity(ctx)
    sections: dict[str, list] = {}
    for section_name, title, icon, url, module in PAGES:
        sections.setdefault(section_name, []).append(
            st.Page(_page_function(module, title), title=title, icon=icon, url_path=url, default=url == "overview"))
    nav = st.navigation(sections, position="sidebar")
    sidebar_status(ctx)
    nav.run()
