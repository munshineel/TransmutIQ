"""Write a reproducibility manifest for the current TransmutIQ build (Stage 10).

Usage (normally called automatically as the last step of `python scripts/run_demo.py`):
    python scripts/build_reproducibility_manifest.py [--db-path FILE] [--out exports/reproducibility_manifest.json]

Records: Git commit (and whether the tree had local changes), Python and platform, installed versions of the
declared dependencies, the synthetic-data seed and source-manifest hash, configured and effective LLM mode
(the API key is never read into the file), warehouse tables and row counts per schema, the latest simulation run
with its metrics signature, and an inventory (size + SHA-256) of every generated file under exports/.
Offline: makes no network calls. Read-only on the database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import duckdb  # noqa: E402

from transmutiq.config.settings import get_settings  # noqa: E402

EXCLUDED_EXPORTS = {"reproducibility_manifest.json"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True, timeout=20)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _declared_packages() -> list[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    specs = project["dependencies"] + project.get("optional-dependencies", {}).get("dev", [])
    return [re.split(r"[<>=!~\[ ]", s, maxsplit=1)[0] for s in specs]


def _package_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for name in _declared_packages():
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def _warehouse(db_path: Path) -> dict:
    if not db_path.exists():
        return {"path": str(db_path), "exists": False}
    con = duckdb.connect(str(db_path), read_only=True,
                         config={"enable_external_access": False, "lock_configuration": True})
    try:
        tables = con.execute("SELECT table_schema, table_name FROM information_schema.tables "
                             "WHERE table_type = 'BASE TABLE' ORDER BY 1, 2").fetchall()
        schemas: dict[str, dict] = {}
        for schema, table in tables:
            rows = con.execute(f'SELECT count(*) FROM "{schema}"."{table}"').fetchone()[0]  # noqa: S608 - catalogue
            entry = schemas.setdefault(schema, {"tables": 0, "rows": 0, "row_counts": {}})
            entry["tables"] += 1
            entry["rows"] += rows
            entry["row_counts"][table] = rows
        latest = None
        if "simulation" in schemas:
            row = con.execute("SELECT simulation_id, name, executed_at, config_hash, metrics_signature, "
                              "invoice_population FROM simulation.simulation_runs ORDER BY executed_at DESC LIMIT 1"
                              ).fetchone()
            if row:
                latest = dict(zip(("simulation_id", "name", "executed_at", "config_hash", "metrics_signature",
                                   "invoice_population"), [str(v) if v is not None else None for v in row],
                                  strict=True))
    finally:
        con.close()
    return {"path": str(db_path.relative_to(ROOT)) if db_path.is_relative_to(ROOT) else str(db_path),
            "exists": True, "size_bytes": db_path.stat().st_size, "schemas": schemas, "latest_simulation": latest}


def _exports(exports_dir: Path) -> dict:
    files = [p for p in sorted(exports_dir.rglob("*")) if p.is_file() and p.name not in EXCLUDED_EXPORTS]
    by_folder: dict[str, dict] = {}
    inventory = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        folder = path.relative_to(exports_dir).parts[0] if len(path.relative_to(exports_dir).parts) > 1 else "."
        size = path.stat().st_size
        agg = by_folder.setdefault(folder, {"files": 0, "bytes": 0})
        agg["files"] += 1
        agg["bytes"] += size
        inventory.append({"path": rel, "bytes": size, "sha256": _sha256(path)})
    return {"folders": by_folder, "file_count": len(inventory), "files": inventory}


def build_manifest(db_path: Path) -> dict:
    settings = get_settings()
    raw_manifest = ROOT / "data" / "raw" / "manifest.json"
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "notice": "TransmutIQ build manifest. Synthetic data (fictional NordWerk GmbH); no credentials recorded.",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": {"commit": _git("rev-parse", "HEAD"), "describe": _git("describe", "--tags", "--always"),
                "tracked_changes": bool(status) if status is not None else None},
        "python": {"version": platform.python_version(), "implementation": platform.python_implementation(),
                   "executable_in_venv": sys.prefix != sys.base_prefix},
        "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine()},
        "packages": _package_versions(),
        "configuration": {"random_seed": settings.random_seed, "llm_mode": settings.llm_mode.value,
                          "effective_llm_mode": settings.effective_llm_mode.value,
                          "groq_key_present": settings.has_groq_credentials},
        "synthetic_data": {"manifest": "data/raw/manifest.json",
                           "manifest_sha256": _sha256(raw_manifest) if raw_manifest.exists() else None},
        "warehouse": _warehouse(db_path),
        "exports": _exports(ROOT / "exports"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "exports" / "reproducibility_manifest.json")
    args = parser.parse_args(argv)
    settings = get_settings()
    db = args.db_path or settings.database_path
    manifest = build_manifest(Path(db).resolve())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    wh = manifest["warehouse"]
    sim = (wh.get("latest_simulation") or {}).get("metrics_signature")
    print(f"reproducibility manifest written to {args.out} (commit {(manifest['git']['commit'] or '?')[:7]}, "
          f"{manifest['exports']['file_count']} export files, metrics signature {sim})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
