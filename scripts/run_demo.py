"""TransmutIQ demo mode: rebuild everything offline from the synthetic data, then (optionally) launch the app.

Usage (from the project folder, virtual environment active):

    python scripts/run_demo.py                 # rebuild the demo warehouse and exports (offline, mock LLM)
    python scripts/run_demo.py --launch        # ... and start the Streamlit application
    python scripts/run_demo.py --regenerate-data --launch   # also regenerate the synthetic dataset (seed 42)

Demo mode guarantees:
* uses only the committed synthetic NordWerk GmbH data (fictional company) — or regenerates it with seed 42;
* never calls Groq, Databricks, Power BI or any other external service (LLM_MODE=mock, no API key passed on);
* rebuilds the local DuckDB warehouse from scratch, so it never depends on a previously generated database; an
  existing warehouse (which may hold saved simulation runs and human reviews) is first copied to data/backups/
  (the newest 5 copies are kept; --no-backup skips this);
* ends by writing exports/reproducibility_manifest.json (commit, Python, package versions, seed, LLM mode,
  warehouse row counts, metrics signature, export inventory);
* is deterministic: the same seed and code produce the same tables and the same simulation metrics.

Exit codes: 0 success, 1 a step failed (the failing step is named).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "transmutiq.duckdb"
BACKUP_DIR = ROOT / "data" / "backups"
KEEP_BACKUPS = 5


def demo_environment() -> dict[str, str]:
    """Child-process environment that forces offline mock mode and drops credentials."""
    env = {k: v for k, v in os.environ.items() if k not in {"GROQ_API_KEY", "DATABRICKS_TOKEN", "DATABRICKS_HOST"}}
    env.update({"LLM_MODE": "mock", "GROQ_API_KEY": "", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def demo_steps(db_path: Path, regenerate: bool) -> list[tuple[str, list[str]]]:
    db = str(db_path)
    steps: list[tuple[str, list[str]]] = []
    if regenerate:
        steps.append(("Generate synthetic NordWerk data (seed 42)", ["scripts/generate_synthetic_data.py", "--seed", "42"]))
    steps += [
        ("Build Bronze/Silver/Gold warehouse", ["scripts/run_data_pipeline.py", "--full-refresh", "--db-path", db]),
        ("Discover the AP process (mock extraction)", ["scripts/run_process_discovery.py", "--mock", "--db-path", db]),
        ("Score automation opportunities and ROI", ["scripts/run_prioritization.py", "--db-path", db]),
        ("Process invoice documents (no LLM)", ["scripts/process_invoice_documents.py", "--llm", "off", "--db-path", db]),
        ("Run the exception agent", ["scripts/run_exception_agent.py", "--db-path", db, "run", "--full-refresh"]),
        ("Run the before/after simulation", ["scripts/run_simulation.py", "--db-path", db, "--name", "demo"]),
        ("Write the Power BI export package", ["scripts/export_powerbi.py", "--db-path", db]),
        ("Write the reproducibility manifest", ["scripts/build_reproducibility_manifest.py", "--db-path", db]),
    ]
    return steps


def backup_existing(db_path: Path, backup_dir: Path = BACKUP_DIR, keep: int = KEEP_BACKUPS) -> Path | None:
    """Copy an existing warehouse before the rebuild deletes it; keep only the newest ``keep`` copies."""
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{db_path.stem}-{datetime.now():%Y%m%dT%H%M%S%f}{db_path.suffix}"
    shutil.copy2(db_path, target)
    backups = sorted(backup_dir.glob(f"{db_path.stem}-*{db_path.suffix}"))
    for old in backups[:-keep] if keep > 0 else []:
        old.unlink()
    return target


def run_steps(steps: list[tuple[str, list[str]]], env: dict[str, str]) -> int:
    total = len(steps)
    started = time.perf_counter()
    for number, (title, args) in enumerate(steps, start=1):
        print(f"\n[{number}/{total}] {title}", flush=True)
        t0 = time.perf_counter()
        result = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, check=False)
        if result.returncode != 0:
            print(f"\nDemo preparation failed at step {number} ({title}), exit code {result.returncode}.", flush=True)
            return 1
        print(f"      done in {time.perf_counter() - t0:.0f} s", flush=True)
    print(f"\nDemo data ready in {time.perf_counter() - started:.0f} s. All data is synthetic (fictional NordWerk GmbH); "
          "LLM steps ran in deterministic mock mode.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--launch", action="store_true", help="start the Streamlit application afterwards")
    parser.add_argument("--regenerate-data", action="store_true",
                        help="regenerate data/raw with seed 42 before building (default: use the committed data)")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB, help="DuckDB file to (re)build")
    parser.add_argument("--port", type=int, default=8501, help="Streamlit port when --launch is used")
    parser.add_argument("--no-backup", action="store_true", help="do not copy an existing warehouse to data/backups/")
    args = parser.parse_args(argv)

    env = demo_environment()
    db_path = args.db_path if args.db_path.is_absolute() else ROOT / args.db_path
    env["DUCKDB_PATH"] = str(db_path)
    if not args.no_backup:
        saved = backup_existing(db_path)
        if saved is not None:
            print(f"Existing warehouse copied to {saved.relative_to(ROOT) if saved.is_relative_to(ROOT) else saved} "
                  "before the rebuild.", flush=True)
    code = run_steps(demo_steps(db_path, args.regenerate_data), env)
    if code != 0 or not args.launch:
        if code == 0:
            print("Start the application with:  python -m streamlit run src/transmutiq/app/main.py", flush=True)
        return code
    print(f"\nStarting TransmutIQ on http://localhost:{args.port} (Ctrl+C to stop) ...", flush=True)
    return subprocess.run([sys.executable, "-m", "streamlit", "run", "src/transmutiq/app/main.py",
                           "--server.port", str(args.port)], cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
