"""Page 6 — Invoice Chatbot (Stage 7): the existing bilingual, read-only chatbot with its safety restrictions."""

from __future__ import annotations

import streamlit as st

from transmutiq.app.components.chat import render_chat
from transmutiq.app.components.layout import badge, footer, page_header
from transmutiq.app.state import AppContext


def render(ctx: AppContext) -> None:
    page_header("Invoice Chatbot", "Ask about invoice status, payments, approvals, block reasons, suppliers and "
                "exceptions — in German or English (Stage 7).", eyebrow="Automate",
                meta="Read-only · whitelisted queries · offline by default")
    st.markdown(
        f"{badge('ok', 'Read-only')} answers come only from 27 whitelisted SQL templates on a read-only connection "
        f"&nbsp; {badge('simulated')} agent decisions are labelled as simulated &nbsp; the chatbot cannot pay, "
        "approve, change data or run SQL. Missing information is stated as unavailable; source templates are shown "
        "under each answer.", unsafe_allow_html=True)
    with st.expander("What can I ask? (supported question types)"):
        st.markdown(
            "- **Invoice status / details**: *Wo ist meine Rechnung INV-000711?* · *Show invoice R2500694*\n"
            "- **Payment status / date**: *Wurde Rechnung INV-000700 bezahlt?* · *When will invoice INV-000716 be "
            "paid?*\n- **Block / rejection reasons** (Stage 6 findings, PO / goods-receipt matching, review status, "
            "drafts): *Why was invoice INV-000643 blocked?*\n- **Overdue invoices**, **pending approvals** (approval "
            "history and outstanding approval steps), **open invoices**: *Welche Rechnungen warten auf Genehmigung?*\n"
            "- **Suppliers**: *Tell me about supplier SUP-0017* · *Welche Lieferanten haben die meisten Ausnahmen?*\n"
            "- **Exception summary**, **processing times**. Follow-ups such as *Und wann wird sie bezahlt?* reuse "
            "the last invoice. Type `reset` to clear the context, `/de` or `/en` to switch language.")
    render_chat(ctx.db_path, embedded=True)
    footer()
