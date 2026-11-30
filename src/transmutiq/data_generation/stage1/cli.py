"""Command-line interface for the Stage 1 NordWerk GmbH synthetic dataset.

Examples::

    python scripts/generate_synthetic_data.py                     # default dataset into data/
    python scripts/generate_synthetic_data.py --profile small --output-dir /tmp/nw
    python scripts/generate_synthetic_data.py --seed 7 --invoices 1500 --purchase-orders 600 \\
        --goods-receipts 700 --formats csv

Exit codes: 0 success, 1 the generated data failed the quality gate, 2 invalid arguments.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from transmutiq.config.logging_config import configure_logging, get_logger
from transmutiq.config.settings import get_settings
from transmutiq.data_generation.stage1.config import SMALL_PROFILE, GenerationConfig
from transmutiq.data_generation.stage1.documents import write_sample_documents
from transmutiq.data_generation.stage1.export import PARQUET_AVAILABLE, write_dataset
from transmutiq.data_generation.stage1.generator import GENERATOR_VERSION, Stage1Generator
from transmutiq.data_generation.stage1.quality import build_quality_report, render_markdown

logger = get_logger("transmutiq.data_generation.stage1.cli")

SIZE_OPTIONS = {
    "suppliers": "number of suppliers (and vendor master records)",
    "employees": "number of NordWerk employees (min. 18 for the role structure)",
    "purchase-orders": "number of purchase orders (goods and services)",
    "goods-receipts": "number of goods receipts (>= number of goods POs)",
    "invoices": "number of invoices including planted duplicates",
    "emails": "target number of e-mails (event-driven mails may exceed it)",
    "support-tickets": "target number of support tickets (may be exceeded)",
    "sample-documents": "number of sample invoice documents to write (0 = none)",
}


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {text!r}") from exc
    if value < 0:
        raise argparse.ArgumentTypeError(f"expected a non-negative number, got {value}")
    return value


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a date as YYYY-MM-DD, got {text!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="generate_synthetic_data",
        description="Generate the Stage 1 synthetic AP dataset for the FICTIONAL company NordWerk GmbH.",
    )
    parser.add_argument("--seed", type=int, default=None, help="random seed (default: RANDOM_SEED setting or 42)")
    parser.add_argument("--profile", choices=["default", "small"], default="default",
                        help="'small' = quick test dataset below the Stage 1 minimums")
    for name, help_text in SIZE_OPTIONS.items():
        parser.add_argument(f"--{name}", type=_positive_int, default=None, help=help_text)
    parser.add_argument("--start-date", type=_iso_date, default=None, help="first day of the data period (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=_iso_date, default=None,
                        help="last day of the data period = snapshot date (YYYY-MM-DD)")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help="root directory; raw/ and ground_truth/ are created inside (default: <repo>/data)")
    parser.add_argument("--formats", default="csv,parquet",
                        help="comma-separated output formats: csv, parquet (CSV is always written)")
    parser.add_argument("--no-quality-gate", action="store_true",
                        help="write the data even if the quality report finds generator defects")
    return parser


def config_from_args(args: argparse.Namespace) -> GenerationConfig:
    values: dict[str, object] = {}
    if args.profile == "small":
        values.update(SMALL_PROFILE)
    seed = args.seed if args.seed is not None else get_settings().random_seed
    values["seed"] = seed
    for name in SIZE_OPTIONS:
        value = getattr(args, name.replace("-", "_"))
        if value is not None:
            values[name.replace("-", "_")] = value
    if args.start_date is not None:
        values["period_start"] = args.start_date
    if args.end_date is not None:
        values["period_end"] = args.end_date
    return GenerationConfig(**values)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    formats = tuple(f.strip().lower() for f in args.formats.split(",") if f.strip())
    unknown = set(formats) - {"csv", "parquet"}
    if unknown:
        parser.print_usage(sys.stderr)
        print(f"error: unsupported format(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    try:
        config = config_from_args(args)
    except ValidationError as exc:
        parser.print_usage(sys.stderr)
        print("error: invalid generation settings:", file=sys.stderr)
        for err in exc.errors():
            loc = ".".join(str(x) for x in err["loc"]) or "configuration"
            print(f"  - {loc}: {err['msg']}", file=sys.stderr)
        return 2
    if "parquet" in formats and not PARQUET_AVAILABLE:
        print("warning: pyarrow is not installed – writing CSV only", file=sys.stderr)

    output_root = args.output_dir or settings.data_dir
    dataset = Stage1Generator(config).generate()
    report = build_quality_report(dataset, config.approval_sla_days, config.price_tolerance,
                                  check_minimums=args.profile == "default")
    defects = report["generator_defects"]
    if defects and not args.no_quality_gate:
        for d in defects[:50]:
            logger.error("Generator defect: %s", d)
        print(f"error: quality gate failed with {len(defects)} generator defect(s); nothing written", file=sys.stderr)
        return 1
    manifest = write_dataset(dataset, output_root, config, formats, report, render_markdown(report), GENERATOR_VERSION)
    samples = []
    if config.sample_documents:
        samples = write_sample_documents(dataset, output_root / "invoices" / "stage1_samples",
                                         config.sample_documents, config.seed)

    print(f"Synthetic data for {dataset.company[0].legal_name} (FICTIONAL) – seed {config.seed}, "
          f"period {config.period_start} to {config.period_end}")
    for name, count in manifest["record_counts"].items():
        print(f"  {name:<28} {count:>7,}")
    print(f"  {'ground truth records':<28} {len(dataset.planted_errors):>7,}")
    print(f"Quality report: {report['status']} ({len(defects)} generator defects)")
    if args.profile == "default" and report["stage1_minimums"]["below_minimum"]:
        print(f"note: below Stage 1 minimums: {report['stage1_minimums']['below_minimum']}")
    print(f"Operational records: {output_root / 'raw'}")
    print(f"Ground truth:        {output_root / 'ground_truth'}  (keep out of detection inputs)")
    if samples:
        print(f"Sample invoices:     {output_root / 'invoices' / 'stage1_samples'} ({len(samples)} documents)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
