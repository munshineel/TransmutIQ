"""First-start bootstrap for hosted deployments (Streamlit Community Cloud).

A fresh cloud container has the code and the committed synthetic data, but no DuckDB warehouse (it is generated and
git-ignored). On a hosted deployment the app therefore builds the offline demo warehouse once per container with
``scripts/run_demo.py`` (deterministic mock LLM, no credentials, no network), then starts normally.

Auto-build is enabled when ``TRANSMUTIQ_AUTO_BUILD=1`` is set, or when the app runs from Streamlit Community Cloud's
checkout folder (``/mount/src``). Locally nothing changes: a missing warehouse is reported with the build command.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
CLOUD_CHECKOUT = "/mount/src"


def auto_build_enabled(root: Path = ROOT, env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    flag = env.get("TRANSMUTIQ_AUTO_BUILD", "").strip().lower()
    if flag in {"0", "false", "no"}:
        return False
    return flag in {"1", "true", "yes"} or root.as_posix().startswith(CLOUD_CHECKOUT)


def build_command(db_path: Path) -> list[str]:
    return [sys.executable, str(ROOT / "scripts" / "run_demo.py"), "--no-backup", "--db-path", str(db_path)]


@st.cache_resource(show_spinner=False)
def _build_once(db_path: str) -> tuple[bool, str]:
    """Run the demo build once per process (cache_resource serialises concurrent sessions)."""
    if Path(db_path).exists():
        return True, "warehouse already present"
    env = {k: v for k, v in os.environ.items() if k not in {"GROQ_API_KEY"}}
    env.update({"LLM_MODE": "mock", "PYTHONUTF8": "1"})
    proc = subprocess.run(build_command(Path(db_path)), cwd=ROOT, env=env, capture_output=True, text=True,
                          check=False, timeout=1800)
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0 and Path(db_path).exists(), output[-4000:]


def ensure_warehouse(db_path: Path) -> None:
    """Build the demo warehouse on hosted deployments; do nothing locally or when it already exists."""
    if db_path.exists() or not auto_build_enabled():
        return
    with st.status("Preparing the demo data (first start of this server, about 1–3 minutes)…", expanded=True) as box:
        st.write("Building the synthetic NordWerk GmbH warehouse offline: Bronze/Silver/Gold, process discovery "
                 "(mock), scoring, documents, exception agent, simulation. No external services are called.")
        ok, log = _build_once(str(db_path))
        if ok:
            box.update(label="Demo data ready", state="complete", expanded=False)
            from transmutiq.app.state import clear_caches

            clear_caches()
        else:
            box.update(label="Building the demo data failed", state="error")
            st.code(log, language="text")
            st.stop()
