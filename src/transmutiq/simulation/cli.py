"""Command-line interface of the Stage 8 business-impact simulation.

Usage:
  python scripts/run_simulation.py [--config FILE] [--name NAME] [--volume-multiplier X] [--no-save] [--json]
  python scripts/run_simulation.py --write-default-config FILE
  python scripts/run_simulation.py --list

Reads the warehouse read-only, prints baseline vs assisted metrics and (unless ``--no-save``) appends the run to
the ``simulation`` schema and writes ``exports/simulation/<id>.json``. Exit codes: 0 success, 2 invalid
arguments/configuration, 3 missing data.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings
from transmutiq.simulation.config import SimulationConfig
from transmutiq.simulation.engine import run_simulation
from transmutiq.simulation.inputs import SimulationInputError, load_inputs
from transmutiq.simulation.store import list_runs, result_to_dict, save_simulation


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run_simulation", description=(
        "Stage 8: before/after simulation of the NordWerk AP workload (baseline manual vs TransmutIQ-assisted). "
        "Measured inputs from the warehouse; estimates from documented assumptions."))
    p.add_argument("--db-path", type=Path, default=None)
    p.add_argument("--config", type=Path, default=None, help="JSON configuration (default: Stage 4-based defaults)")
    p.add_argument("--name", default=None)
    p.add_argument("--volume-multiplier", type=float, default=None, help="hypothetical volume scaling")
    p.add_argument("--no-save", action="store_true", help="compute and print only")
    p.add_argument("--json", action="store_true")
    p.add_argument("--list", action="store_true", help="list saved runs")
    p.add_argument("--write-default-config", type=Path, default=None, metavar="FILE")
    p.add_argument("--output-dir", type=Path, default=None, help="JSON exports (default: exports/simulation)")
    p.add_argument("--log-level", default="WARNING")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 2
    configure_logging(args.log_level)
    settings = get_settings()
    db = args.db_path or settings.database_path
    if args.write_default_config:
        args.write_default_config.write_text(SimulationConfig.load(None).to_json(), encoding="utf-8")
        print(f"default configuration written to {args.write_default_config}")
        return 0
    if args.list:
        if not Path(db).exists():
            print(f"Database not found: {db}", file=sys.stderr)
            return 3
        print(list_runs(db).to_string(index=False))
        return 0
    try:
        cfg = SimulationConfig.load(args.config)
        updates = {k: v for k, v in (("name", args.name), ("volume_multiplier", args.volume_multiplier)) if v}
        if updates:
            cfg = SimulationConfig.model_validate({**cfg.model_dump(), **updates})
    except (ValidationError, OSError, json.JSONDecodeError) as exc:
        print(f"Invalid configuration: {exc}", file=sys.stderr)
        return 2
    try:
        inputs = load_inputs(db, settings.protected_dirs)
    except SimulationInputError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    result = run_simulation(inputs, cfg)
    export = None
    if not args.no_save:
        out = args.output_dir or settings.exports_dir / "simulation"
        export = save_simulation(db, result, protected_dirs=settings.protected_dirs, export_dir=out)
    if args.json:
        print(json.dumps(result_to_dict(result), indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"Simulation {result.simulation_id} — {result.invoice_population} invoices, {result.months_observed} months "
          "(synthetic NordWerk data)")
    for m in result.metrics:
        value = "—" if m.value is None else f"{m.value:,.2f}"
        print(f"  [{m.basis:9}] {m.label} ({m.scenario}): {value} {m.unit}")
    for note in result.notes:
        print(f"  note: {note}")
    print(f"  saved: {'no (--no-save)' if args.no_save else 'simulation schema' + (f', {export}' if export else '')}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
