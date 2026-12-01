"""TransmutIQ — Intelligent Accounts Payable Transformation Platform (Streamlit entry point).

Run from the project folder:  streamlit run src/transmutiq/app/main.py
(``streamlit run app/streamlit_app.py`` and ``scripts\\run_app.bat`` start the same application.)
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2]
if str(_SRC) not in sys.path:  # allow running without `pip install -e .`
    sys.path.insert(0, str(_SRC))

import streamlit as st  # noqa: E402

from transmutiq.app import navigation  # noqa: E402


def main() -> None:
    st.set_page_config(page_title="TransmutIQ · AP Transformation", page_icon="📊", layout="wide",
                       initial_sidebar_state="expanded")
    navigation.run()


if __name__ == "__main__":  # `streamlit run` executes the script as __main__
    main()
