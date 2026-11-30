"""Write / read the Stage 1 dataset (CSV baseline, Parquet where pyarrow is available).

Layout under an output root (default: the repository's ``data/`` directory)::

    raw/<table>/<table>.csv|.parquet        operational records (what detectors may read)
    raw/manifest.json                       files, counts, schemas, seed, configuration
    ground_truth/planted_errors/            planted + emergent error labels
    ground_truth/communication_links/       true invoice/supplier of each e-mail/ticket
    ground_truth/generation_metadata/       generation_config.json (deterministic),
                                            run_metadata.json (timestamps, versions)
    ground_truth/quality_reports/           quality_report.json / .md
    ground_truth/manifest.json

``load_operational`` never touches ``ground_truth/``; ground truth must be loaded
explicitly with ``load_ground_truth`` (evaluation code only).
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from importlib import metadata
from pathlib import Path
from types import UnionType
from typing import Any, Union, get_args, get_origin

from pydantic import BaseModel

from transmutiq.data_generation.stage1.config import GenerationConfig
from transmutiq.data_generation.stage1.models import (
    GROUND_TRUTH_ENTITIES,
    OPERATIONAL_ENTITIES,
    Stage1Dataset,
)

DATASET_NAME = "nordwerk_stage1"
RAW_DIRNAME = "raw"
GT_DIRNAME = "ground_truth"
DISCLAIMER = "Fictional company and fully synthetic data. Not real business records."

try:  # Parquet is optional at runtime; CSV is always written.
    import pyarrow as pa
    import pyarrow.parquet as pq

    PARQUET_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without pyarrow
    PARQUET_AVAILABLE = False


class GroundTruthAccessError(RuntimeError):
    """Raised when operational loading is pointed at the ground-truth directory."""


# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------
def _base_type(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin in (Union, UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return _base_type(args[0])
    if origin is not None and getattr(annotation, "__metadata__", None) is not None:
        return _base_type(get_args(annotation)[0])
    return annotation


def _logical_type(model: type[BaseModel], field: str) -> str:
    info = model.model_fields[field]
    t = _base_type(info.annotation)
    if get_origin(t) is list:
        return "list[string]"
    if isinstance(t, type):
        if issubclass(t, Enum):
            return "string(enum)"
        if t is bool:
            return "boolean"
        if t is int:
            return "integer"
        if t is Decimal:
            return f"decimal(18,{_decimal_scale(field)})"
        if t is datetime:
            return "timestamp"
        if t is date:
            return "date"
    return "string"


def _decimal_scale(field: str) -> int:
    if "rate" in field or "percent" in field:
        return 4
    if "quantity" in field:
        return 3
    return 2


def columns_of(model: type[BaseModel]) -> list[str]:
    """Output column order: identifiers declared on the class first, then inherited fields."""
    own = [f for f in getattr(model, "__annotations__", {}) if f in model.model_fields]
    return own + [f for f in model.model_fields if f not in own]


def schema_of(model: type[BaseModel]) -> list[dict[str, Any]]:
    fields = model.model_fields
    return [
        {"name": name, "type": _logical_type(model, name), "nullable": not fields[name].is_required()
         or type(None) in get_args(fields[name].annotation)}
        for name in columns_of(model)
    ]


def _arrow_schema(model: type[BaseModel]) -> Any:
    mapping = {"boolean": pa.bool_(), "integer": pa.int64(), "timestamp": pa.timestamp("s"), "date": pa.date32()}
    fields = []
    for col in schema_of(model):
        t = col["type"]
        if t.startswith("decimal"):
            arrow_t = pa.decimal128(18, _decimal_scale(col["name"]))
        else:
            arrow_t = mapping.get(t, pa.string())
        fields.append(pa.field(col["name"], arrow_t, nullable=True))
    return pa.schema(fields)


def _row_python(rec: BaseModel) -> dict[str, Any]:
    row = {}
    for name in columns_of(type(rec)):
        value = getattr(rec, name)
        if isinstance(value, Enum):
            value = value.value
        elif isinstance(value, list):
            value = ";".join(value)
        row[name] = value
    return row


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------
def _write_csv(path: Path, model: type[BaseModel], rows: list[BaseModel]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = columns_of(model)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for rec in rows:
            data = rec.model_dump(mode="json")
            writer.writerow({k: "" if data[k] is None else (";".join(data[k]) if isinstance(data[k], list) else data[k])
                             for k in fields})
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_parquet(path: Path, model: type[BaseModel], rows: list[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist([_row_python(r) for r in rows], schema=_arrow_schema(model))
    pq.write_table(table, path, compression="snappy")


def _write_table(root: Path, name: str, model: type[BaseModel], rows: list[BaseModel], formats: tuple[str, ...],
                 base: Path) -> dict[str, Any]:
    folder = root / name
    entry: dict[str, Any] = {"records": len(rows), "files": {}}
    csv_path = folder / f"{name}.csv"
    entry["files"]["csv"] = {"path": csv_path.relative_to(base).as_posix(), "sha256": _write_csv(csv_path, model, rows)}
    if "parquet" in formats and PARQUET_AVAILABLE:
        pq_path = folder / f"{name}.parquet"
        _write_parquet(pq_path, model, rows)
        entry["files"]["parquet"] = {"path": pq_path.relative_to(base).as_posix()}
    entry["schema"] = schema_of(model)
    return entry


def _dump_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def write_dataset(dataset: Stage1Dataset, output_root: Path, config: GenerationConfig,
                  formats: tuple[str, ...] = ("csv", "parquet"), quality_report: dict[str, Any] | None = None,
                  quality_markdown: str | None = None, generator_version: str = "") -> dict[str, Any]:
    """Write operational tables and ground truth into separate directory trees."""
    raw_root = output_root / RAW_DIRNAME
    gt_root = output_root / GT_DIRNAME
    tables = {name: _write_table(raw_root, name, model, getattr(dataset, name), formats, output_root)
              for name, model in OPERATIONAL_ENTITIES.items()}
    gt_tables = {name: _write_table(gt_root, name, model, getattr(dataset, name), formats, output_root)
                 for name, model in GROUND_TRUTH_ENTITIES.items()}
    parquet_written = "parquet" in formats and PARQUET_AVAILABLE
    manifest = {
        "dataset": DATASET_NAME,
        "company": dataset.company[0].legal_name,
        "synthetic": True,
        "disclaimer": DISCLAIMER,
        "generator_version": generator_version,
        "seed": config.seed,
        "data_period": {"start": config.period_start.isoformat(), "end": config.period_end.isoformat(),
                        "snapshot_date": config.snapshot_date.isoformat()},
        "configuration": config.as_manifest(),
        "formats": {"csv": True, "parquet": parquet_written,
                    "note": "CSV hashes are byte-reproducible; Parquet files are logically identical but their "
                            "bytes depend on the pyarrow version, so no Parquet hash is recorded."},
        "encoding": "UTF-8",
        "list_columns": "lists are stored as ';'-separated strings",
        "record_counts": {k: v["records"] for k, v in tables.items()},
        "tables": tables,
        "ground_truth_location": f"../{GT_DIRNAME}/ (never load into detection inputs)",
    }
    _dump_json(raw_root / "manifest.json", manifest)
    meta_dir = gt_root / "generation_metadata"
    _dump_json(meta_dir / "generation_config.json", {"seed": config.seed, "generator_version": generator_version,
                                                      "configuration": config.as_manifest()})
    _dump_json(meta_dir / "run_metadata.json", run_metadata())
    if quality_report is not None:
        _dump_json(gt_root / "quality_reports" / "quality_report.json", quality_report)
    if quality_markdown is not None:
        path = gt_root / "quality_reports" / "quality_report.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(quality_markdown, encoding="utf-8")
    gt_manifest = {
        "dataset": DATASET_NAME,
        "note": "Ground truth for evaluating detection (precision/recall). Must never be joined into the "
                "operational inputs of detection, extraction or chatbot components.",
        "seed": config.seed,
        "record_counts": {k: v["records"] for k, v in gt_tables.items()},
        "labels_by_category": dict(sorted(
            (c, sum(1 for lab in dataset.planted_errors if lab.error_category.value == c))
            for c in {lab.error_category.value for lab in dataset.planted_errors})),
        "tables": gt_tables,
    }
    _dump_json(gt_root / "manifest.json", gt_manifest)
    return manifest


def run_metadata() -> dict[str, Any]:
    """Non-deterministic information about a generation run (kept out of business records)."""
    versions = {}
    for pkg in ("pydantic", "pandas", "pyarrow"):
        try:
            versions[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            versions[pkg] = None
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": platform.platform(terse=True),
        "package_versions": versions,
    }


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------
def _cell(value: str) -> str | None:
    r"""Empty string -> None; CRLF inside a field -> LF.

    The generator only ever writes ``\n``. A Windows checkout with
    ``core.autocrlf=true`` (or a file re-saved by an editor) turns line breaks
    inside quoted multi-line fields, such as e-mail bodies, into ``\r\n``.
    Normalising here keeps loaded records identical to the generated ones.
    """
    if value == "":
        return None
    return value.replace("\r\n", "\n") if "\r" in value else value


def _read_csv(path: Path, model: type[BaseModel]) -> list[Any]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [model.model_validate({k: _cell(v) for k, v in row.items()}) for row in csv.DictReader(handle)]


def read_parquet_table(path: Path, model: type[BaseModel]) -> list[Any]:
    if not PARQUET_AVAILABLE:  # pragma: no cover
        raise RuntimeError("pyarrow is not installed")
    rows = pq.read_table(path).to_pylist()
    return [model.model_validate({k: (None if v == "" else v) for k, v in row.items()}) for row in rows]


def _assert_operational(path: Path) -> None:
    if GT_DIRNAME in {p.name for p in [path, *path.parents]}:
        raise GroundTruthAccessError(f"refusing to load operational data from a ground-truth path: {path}")


def load_operational(output_root: Path, fmt: str = "csv") -> dict[str, list[Any]]:
    """Load and re-validate operational tables only. Never reads ``ground_truth/``."""
    raw_root = output_root / RAW_DIRNAME
    _assert_operational(raw_root)
    out = {}
    for name, model in OPERATIONAL_ENTITIES.items():
        path = raw_root / name / f"{name}.{fmt}"
        out[name] = _read_csv(path, model) if fmt == "csv" else read_parquet_table(path, model)
    return out


def load_ground_truth(output_root: Path, fmt: str = "csv") -> dict[str, list[Any]]:
    """Explicitly load ground truth (for evaluation and generator tests only)."""
    gt_root = output_root / GT_DIRNAME
    out = {}
    for name, model in GROUND_TRUTH_ENTITIES.items():
        path = gt_root / name / f"{name}.{fmt}"
        out[name] = _read_csv(path, model) if fmt == "csv" else read_parquet_table(path, model)
    return out


def load_dataset(output_root: Path, fmt: str = "csv") -> Stage1Dataset:
    """Operational + ground truth as one in-memory object (generator verification only)."""
    return Stage1Dataset(**load_operational(output_root, fmt), **load_ground_truth(output_root, fmt))
