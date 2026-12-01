"""TransmutIQ Streamlit launcher (kept for compatibility with Stage 7).

Start with:  streamlit run app/streamlit_app.py   (same as: streamlit run src/transmutiq/app/main.py)

Stage 8 replaced the minimal Stage 7 landing page with the full enterprise application in
``src/transmutiq/app``; this file only starts it. The stand-alone Stage 7 chat page
``app/pages/1_Invoice_Assistant.py`` still works on its own (it is ignored when st.navigation is used).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from transmutiq.app.main import main  # noqa: E402

main()
