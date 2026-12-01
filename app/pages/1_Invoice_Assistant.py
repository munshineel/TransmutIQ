"""Stage 7 page: German/English invoice-status chatbot (read-only, offline by default)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import components._paths  # noqa: E402,F401  (adds src/ to sys.path)
import streamlit as st  # noqa: E402

from components.chat import render_chat  # noqa: E402

st.set_page_config(page_title="TransmutIQ · Invoice assistant", page_icon="💬", layout="wide")
render_chat()
