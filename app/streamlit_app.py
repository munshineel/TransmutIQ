"""TransmutIQ Streamlit entry point.

Start with:  streamlit run app/streamlit_app.py

Stage 7 adds only the invoice-assistant page (pages/1_Invoice_Assistant.py). The integrated dashboard
(before/after simulation, discovery, prioritisation and agent views) belongs to Stage 8 and will extend this app
instead of creating a second one.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import components._paths  # noqa: E402,F401  (adds src/ to sys.path)
import streamlit as st  # noqa: E402

from transmutiq.config.settings import get_settings  # noqa: E402

st.set_page_config(page_title="TransmutIQ", page_icon="📊", layout="wide")
st.title("TransmutIQ")
st.write(
    "AI-assisted finance transformation for accounts payable — fictional NordWerk GmbH, synthetic data only.")
db = get_settings().database_path
if db.exists():
    st.success(f"Warehouse found: `{db.name}`")
else:
    st.warning("No warehouse yet. Run `python scripts/run_data_pipeline.py --full-refresh` first.")
st.page_link("pages/1_Invoice_Assistant.py", label="💬 Invoice assistant / Rechnungsassistent (Stage 7)")
st.caption("The integrated dashboard is planned for Stage 8.")
