#!/usr/bin/env sh
# TransmutIQ - run the full test suite (macOS/Linux, offline). Extra arguments are passed to pytest.
set -e
cd "$(dirname "$0")/.."
export LLM_MODE=mock
unset RUN_LIVE_LLM_TESTS
python -m compileall -q src scripts tests app
exec python -m pytest -q "$@"
