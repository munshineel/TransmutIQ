"""Operational source discovery, ground-truth guard, checksums and schema inspection.

Sources are the Stage 1 operational tables under ``data/raw/<table>/<table>.csv|.parquet``.
When ``data/raw/manifest.json`` exists it is the contract: it names the tables,
their column order, logical types, nullability, record counts and CSV SHA-256
hashes. Without a manifest, table folders are scanned.

``data/ground_truth`` is never a source. Discovery refuses any path inside it,
and ``data/raw/stage0`` (the superseded Stage 0 prototype) is not ingested.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from transmutiq.config.logging_config import get_logger
from transmutiq.data_generation.stage1.export import GroundTruthAccessError
from transmutiq.data_platform.database import DataPlatformError

logger = get_logger(__name__)

SUPPORTED_FORMATS: tuple[str, ...] = ("csv", "parquet")
GROUND_TRUTH_DIRNAME = "ground_truth"
# Folders under data/raw that are not Stage 1 operational tables.
EXCLUDED_RAW_DIRS: frozenset[str] = frozenset({"stage0", GROUND_TRUTH_DIRNAME})
MANIFEST_NAME = "manifest.json"


class SourceDiscoveryError(DataPlatformError):
    """No usable source, an unsupported format or a broken manifest."""


class SchemaMismatchError(DataPlatformError):
    """A source file's columns differ from the expected Stage 1 schema."""


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    logical_type: str
    nullable: bool


@dataclass(frozen=True)
class SourceFile:
    """One operational source file selected for ingestion."""

    dataset: str
    path: Path
    fmt: str
    checksum: str
    size_bytes: int
    expected_records: int | None = None
    manifest_checksum: str | None = None
    columns: tuple[ColumnSpec, ...] = field(default_factory=tuple)

    @property
    def bronze_table(self) -> str:
        return f"bronze.{self.dataset}"

    @property
    def checksum_matches_manifest(self) -> bool | None:
        if self.manifest_checksum is None:
            return None
        return self.checksum == self.manifest_checksum

    def display_path(self, root: Path) -> str:
        """Path relative to the project root, with forward slashes (stable on Windows)."""
        try:
            return self.path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return self.path.resolve().as_posix()


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def assert_not_ground_truth(path: Path, ground_truth_dir: Path | None = None) -> None:
    """Refuse any path inside ``ground_truth`` (by name anywhere in the path, or by location)."""
    resolved = path.resolve()
    if GROUND_TRUTH_DIRNAME in {p.name for p in [resolved, *resolved.parents]}:
        raise GroundTruthAccessError(f"refusing to ingest from a ground-truth path: {path}")
    if ground_truth_dir is not None and is_within(resolved, ground_truth_dir):
        raise GroundTruthAccessError(f"refusing to ingest from the ground-truth directory: {path}")


def file_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(raw_dir: Path) -> dict[str, Any] | None:
    path = raw_dir / MANIFEST_NAME
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SourceDiscoveryError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(manifest.get("tables"), dict):
        raise SourceDiscoveryError(f"{path} has no 'tables' section")
    return manifest


def discover_sources(raw_dir: Path, fmt: str = "csv", ground_truth_dir: Path | None = None) -> list[SourceFile]:
    """Find the operational source files to ingest, in a stable (alphabetical) order."""
    if fmt not in SUPPORTED_FORMATS:
        raise SourceDiscoveryError(f"unsupported source format {fmt!r}; use one of {SUPPORTED_FORMATS}")
    assert_not_ground_truth(raw_dir, ground_truth_dir)
    if not raw_dir.is_dir():
        raise SourceDiscoveryError(f"source directory not found: {raw_dir}")

    manifest = load_manifest(raw_dir)
    specs: dict[str, dict[str, Any]] = {}
    if manifest is not None:
        specs = manifest["tables"]
        names = sorted(specs)
    else:
        logger.warning("no %s in %s; scanning table folders", MANIFEST_NAME, raw_dir)
        names = sorted(
            d.name for d in raw_dir.iterdir()
            if d.is_dir() and d.name not in EXCLUDED_RAW_DIRS and (d / f"{d.name}.{fmt}").is_file()
        )

    sources: list[SourceFile] = []
    for name in names:
        if name in EXCLUDED_RAW_DIRS:
            continue
        path = raw_dir / name / f"{name}.{fmt}"
        assert_not_ground_truth(path, ground_truth_dir)
        if not path.is_file():
            raise SourceDiscoveryError(f"source file for dataset {name!r} not found: {path}")
        spec = specs.get(name, {})
        columns = tuple(
            ColumnSpec(c["name"], c.get("type", "string"), bool(c.get("nullable", True)))
            for c in spec.get("schema", [])
        )
        manifest_checksum = spec.get("files", {}).get(fmt, {}).get("sha256") if spec else None
        sources.append(SourceFile(
            dataset=name,
            path=path,
            fmt=fmt,
            checksum=file_sha256(path),
            size_bytes=path.stat().st_size,
            expected_records=spec.get("records"),
            manifest_checksum=manifest_checksum,
            columns=columns,
        ))
    if not sources:
        raise SourceDiscoveryError(f"no operational {fmt} sources found in {raw_dir}")
    logger.info("discovered %d %s source datasets in %s", len(sources), fmt, raw_dir)
    return sources


def read_source_columns(source: SourceFile) -> list[str]:
    """Column names as stored in the file (CSV header or Parquet schema)."""
    if source.fmt == "csv":
        with source.path.open("r", encoding="utf-8-sig", newline="") as handle:
            header = next(csv.reader(handle), None)
        if not header:
            raise SchemaMismatchError(f"{source.path} is empty or has no header row")
        return header
    import pyarrow.parquet as pq

    return list(pq.read_schema(source.path).names)


def count_source_records(source: SourceFile) -> int:
    """Independent record count (Python csv module / Parquet metadata), used for reconciliation."""
    if source.fmt == "csv":
        with source.path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            return sum(1 for _ in reader)
    import pyarrow.parquet as pq

    return int(pq.ParquetFile(source.path).metadata.num_rows)


def check_schema(source: SourceFile) -> list[str]:
    """Return the file's columns after verifying them against the manifest contract."""
    actual = read_source_columns(source)
    if len(set(actual)) != len(actual):
        raise SchemaMismatchError(f"{source.path}: duplicate column names {actual}")
    if source.columns:
        expected = [c.name for c in source.columns]
        if actual != expected:
            missing = [c for c in expected if c not in actual]
            extra = [c for c in actual if c not in expected]
            raise SchemaMismatchError(
                f"{source.path}: columns do not match the Stage 1 schema "
                f"(missing={missing}, unexpected={extra}, order_matches={sorted(actual) == sorted(expected)})"
            )
    return actual
