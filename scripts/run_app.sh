#!/usr/bin/env sh
# TransmutIQ - start the Streamlit application (macOS/Linux). Builds the warehouse first if it is missing.
set -e
cd "$(dirname "$0")/.."
if [ ! -f data/transmutiq.duckdb ]; then
  python scripts/run_demo.py
fi
exec python -m streamlit run src/transmutiq/app/main.py "$@"
