#!/usr/bin/env sh
# TransmutIQ - start the Streamlit application (macOS/Linux). Builds the warehouse first if it is missing.
set -e
cd "$(dirname "$0")/.."
if [ ! -f data/transmutiq.duckdb ]; then
  python scripts/run_data_pipeline.py --full-refresh
  python scripts/run_process_discovery.py --mock
  python scripts/run_prioritization.py
  python scripts/process_invoice_documents.py
  python scripts/run_exception_agent.py run --full-refresh
fi
exec python -m streamlit run src/transmutiq/app/main.py "$@"
