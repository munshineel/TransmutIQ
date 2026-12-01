"""Run the Stage 6 AP exception agent (offline by default; simulated decisions only).

Usage:  python scripts/run_exception_agent.py run [--mode operational|documents|both] [--full-refresh]
        python scripts/run_exception_agent.py queue | review AUDIT_ID --reviewer ID --decision D [--reason R]
        python scripts/run_exception_agent.py show KEY | verify-audit
Run with --help for all options. Equivalent to:  python -m transmutiq.agents.cli
Needs the Stage 2 warehouse (python scripts/run_data_pipeline.py --full-refresh); documents mode needs the
Stage 5 results (python scripts/process_invoice_documents.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.agents.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
