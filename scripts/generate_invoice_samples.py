"""Regenerate the Stage 5 synthetic invoice samples (fictional NordWerk GmbH data only).

Usage:  python scripts/generate_invoice_samples.py [--raw-dir data/raw] [--output-dir data/invoices/stage5_samples]
Builds the documents from the Stage 1 operational tables (never from labels) and writes the test
expectations to tests/fixtures/document_intelligence/sample_expectations.json.
Needs the dev extra (reportlab):  pip install -e ".[dev]"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from transmutiq.document_intelligence.samples import generate_samples  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw")
    p.add_argument("--output-dir", type=Path, default=ROOT / "data" / "invoices" / "stage5_samples")
    p.add_argument("--expectations", type=Path,
                   default=ROOT / "tests" / "fixtures" / "document_intelligence" / "sample_expectations.json")
    args = p.parse_args(argv)
    manifest = generate_samples(args.raw_dir, args.output_dir, args.expectations)
    print(f"wrote {len(manifest)} synthetic sample documents to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
