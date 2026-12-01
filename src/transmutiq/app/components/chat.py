"""Streamlit chat component for the Stage 7 invoice-status chatbot.

Renders language selection, chat history, chat input, a clear-conversation control, loading and error states,
example questions for the empty state and readable result tables (with the SQL templates used as source references).
Used by the Stage 8 application page and by the stand-alone Stage 7 page ``app/pages/1_Invoice_Assistant.py``. All answers come from
:class:`transmutiq.chatbot.InvoiceChatbot` (read-only, offline by default).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from transmutiq.chatbot import InvoiceChatbot, Language, ResponseKind
from transmutiq.chatbot.cli import DEMO_QUESTIONS
from transmutiq.config.settings import get_settings

UI = {
    "de": {
        "title": "Rechnungsassistent", "lang": "Sprache", "clear": "Gespräch löschen",
        "input": "Frage zu einer Rechnung oder einem Lieferanten …", "thinking": "Suche in der Datenbank …",
        "empty": "Stellen Sie eine Frage zu Rechnungen, Zahlungen, Genehmigungen oder Lieferanten. Beispiele:",
        "details": "Datenbasis anzeigen", "simulated": "enthält eine simulierte Agentenentscheidung",
        "ref": "Stichtag", "nodb": "Die Datenbank wurde nicht gefunden: {path}. Bitte zuerst ausführen: "
        "`python scripts/run_data_pipeline.py --full-refresh` und `python scripts/run_exception_agent.py run`.",
        "caption": "Fiktive NordWerk GmbH · synthetische Daten · nur Lesezugriff · LLM: {llm}",
        "error": "Bei der Antwort ist ein Fehler aufgetreten. Es wurden keine Daten geändert.",
    },
    "en": {
        "title": "Invoice assistant", "lang": "Language", "clear": "Clear conversation",
        "input": "Ask about an invoice or a supplier …", "thinking": "Searching the database …",
        "empty": "Ask about invoices, payments, approvals or suppliers. Examples:",
        "details": "Show underlying data", "simulated": "contains a simulated agent decision",
        "ref": "Reference date", "nodb": "Database not found: {path}. Please run "
        "`python scripts/run_data_pipeline.py --full-refresh` and `python scripts/run_exception_agent.py run` first.",
        "caption": "Fictional NordWerk GmbH · synthetic data · read-only · LLM: {llm}",
        "error": "Something went wrong while answering. No data was changed.",
    },
}


def _bot(db_path: Path, lang: str) -> InvoiceChatbot:
    state = st.session_state
    if "chat_bot" not in state:
        state.chat_bot = InvoiceChatbot(db_path, language=lang, llm_mode=state.get("chat_llm_mode", "off"))
        state.chat_history = []
    return state.chat_bot


def _table(rows: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in df.columns:
        if df[col].map(lambda v: hasattr(v, "as_tuple")).any():  # Decimal -> string keeps exact cents
            df[col] = df[col].map(lambda v: None if v is None else f"{v:.2f}")
    return df


def render_chat(db_path: Path | None = None, *, embedded: bool = False) -> None:
    """Chat UI. ``embedded=True`` is used inside the enterprise app (page header drawn by the caller)."""
    settings = get_settings()
    db = Path(db_path) if db_path else settings.database_path
    state = st.session_state
    lang = state.get("chat_lang", "de")
    t = UI[lang]

    with st.sidebar:
        choice = st.radio(t["lang"], ["Deutsch", "English"], index=0 if lang == "de" else 1, key="chat_lang_radio")
        new_lang = "de" if choice == "Deutsch" else "en"
        if new_lang != lang:
            state.chat_lang = new_lang
            if "chat_bot" in state:
                state.chat_bot.set_language(Language(new_lang))
            st.rerun()
        if st.button(UI[lang]["clear"], key="chat_clear"):
            state.chat_history = []
            if "chat_bot" in state:
                state.chat_bot.reset()
            st.rerun()

    if not embedded:
        st.title(t["title"])
    if not db.exists():
        st.error(t["nodb"].format(path=db))
        return
    bot = _bot(db, lang)
    st.caption(t["caption"].format(llm=bot.llm.mode))

    pending = state.pop("chat_pending", None)
    history: list[dict[str, Any]] = state.setdefault("chat_history", [])
    if not history and pending is None:
        st.info(t["empty"])
        cols = st.columns(2)
        for i, q in enumerate(DEMO_QUESTIONS[Language(lang)][:6]):
            if cols[i % 2].button(q, key=f"chat_example_{i}"):
                state.chat_pending = q
                st.rerun()

    for msg in history:
        _render_message(msg, t)

    question = st.chat_input(t["input"]) or pending
    if question:
        history.append({"role": "user", "text": question})
        _render_message(history[-1], t)
        with st.chat_message("assistant"), st.spinner(t["thinking"]):
            try:
                resp = bot.ask(question)
                msg = {"role": "assistant", "text": resp.text, "kind": resp.kind.value, "table": resp.table,
                       "simulated": resp.contains_simulated_decision, "reference_date": resp.reference_date,
                       "templates": resp.templates_used}
            except Exception:  # noqa: BLE001 - never show a stack trace to the user
                msg = {"role": "assistant", "text": t["error"], "kind": ResponseKind.ERROR.value}
        history.append(msg)
        st.rerun()


def _render_message(msg: dict[str, Any], t: dict[str, str]) -> None:
    with st.chat_message(msg["role"]):
        if msg.get("kind") == ResponseKind.ERROR.value:
            st.error(msg["text"])
        else:
            st.markdown(msg["text"].replace("\n", "  \n"))
        notes = []
        if msg.get("simulated"):
            notes.append("⚠️ " + t["simulated"])
        if msg.get("reference_date"):
            notes.append(f"{t['ref']}: {msg['reference_date']}")
        if notes:
            st.caption(" · ".join(notes))
        if msg.get("table"):
            with st.expander(t["details"]):
                st.dataframe(_table(msg["table"]), hide_index=True)
                if msg.get("templates"):
                    st.caption("SQL templates: " + ", ".join(dict.fromkeys(msg["templates"])))
