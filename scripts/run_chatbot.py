"""Run the Stage 7 German/English invoice-status chatbot (read-only, offline by default).

Usage:  python scripts/run_chatbot.py                         # interactive
        python scripts/run_chatbot.py --ask "Welche Rechnungen sind überfällig?"
        python scripts/run_chatbot.py --demo --language en
Run with --help for all options. Equivalent to:  python -m transmutiq.chatbot.cli
Needs the Stage 2 warehouse (python scripts/run_data_pipeline.py --full-refresh); block reasons and supplier
exceptions additionally use the Stage 6 results (python scripts/run_exception_agent.py run).
Web UI:  streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.chatbot.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
