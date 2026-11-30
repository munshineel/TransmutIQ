"""DuckDB connection management, schema creation and SQL-file execution.

The warehouse is a single DuckDB file (default ``data/transmutiq.duckdb``,
override with ``DUCKDB_PATH`` or ``--db-path``) with four schemas:

* ``bronze``   - source records as ingested (no business corrections)
* ``silver``   - typed, standardised, validated records with quality flags
* ``gold``     - business-ready analytical datasets, built only by SQL files in ``sql/gold``
* ``metadata`` - ingestion log, pipeline runs, step log, quality results

Ground-truth labels are never loaded into any schema (see ``transmutiq.config.data_access``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import Settings, get_settings

logger = get_logger(__name__)

SCHEMAS: tuple[str, ...] = ("bronze", "silver", "gold", "metadata")


class DataPlatformError(RuntimeError):
    """Base class for data-platform failures with a clear, user-facing message."""


class SqlExecutionError(DataPlatformError):
    """A SQL transformation file failed."""


@dataclass(frozen=True)
class PlatformPaths:
    """All filesystem locations the data platform uses. Every path is configurable."""

    project_root: Path
    raw_dir: Path
    protected_dirs: tuple[Path, ...]
    database_path: Path
    sql_dir: Path
    output_dir: Path

    @property
    def silver_sql_dir(self) -> Path:
        return self.sql_dir / "silver"

    @property
    def gold_sql_dir(self) -> Path:
        return self.sql_dir / "gold"

    @property
    def reports_dir(self) -> Path:
        return self.output_dir / "reports"

    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        raw_dir: Path | None = None,
        database_path: Path | None = None,
        output_dir: Path | None = None,
        sql_dir: Path | None = None,
    ) -> PlatformPaths:
        s = settings or get_settings()
        return cls(
            project_root=s.project_root,
            raw_dir=Path(raw_dir) if raw_dir else s.raw_dir,
            protected_dirs=s.protected_dirs,
            database_path=Path(database_path) if database_path else s.database_path,
            sql_dir=Path(sql_dir) if sql_dir else s.sql_dir,
            output_dir=Path(output_dir) if output_dir else s.exports_dir,
        )


@dataclass
class Database:
    """Thin wrapper around a DuckDB connection to the warehouse file."""

    path: Path
    variables: dict[str, Any] = field(default_factory=dict)
    _con: duckdb.DuckDBPyConnection | None = None

    # -- lifecycle -------------------------------------------------------
    def connect(self, read_only: bool = False) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            if self.path.stem.lower() in SCHEMAS:
                # DuckDB names the catalog after the file stem; 'bronze.duckdb' would make 'bronze' ambiguous.
                raise DataPlatformError(f"the database file name must not be a schema name {SCHEMAS}: {self.path}")
            if not read_only:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            elif not self.path.exists():
                raise DataPlatformError(f"DuckDB database not found: {self.path}. Run the pipeline first.")
            try:
                self._con = duckdb.connect(str(self.path), read_only=read_only)
            except duckdb.IOException as exc:  # e.g. file locked by another process (common on Windows)
                raise DataPlatformError(f"cannot open DuckDB database {self.path}: {exc}") from exc
            logger.debug("opened DuckDB %s (read_only=%s)", self.path, read_only)
        return self._con

    @property
    def con(self) -> duckdb.DuckDBPyConnection:
        return self.connect()

    def close(self) -> None:
        if self._con is not None:
            try:
                self._con.close()
            finally:
                self._con = None
                logger.debug("closed DuckDB %s", self.path)

    def __enter__(self) -> Database:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- schema management -----------------------------------------------
    def initialize(self) -> None:
        """Create the four schemas (idempotent)."""
        for schema in SCHEMAS:
            self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    def drop_schema(self, schema: str) -> None:
        if schema not in SCHEMAS:
            raise ValueError(f"unknown schema {schema!r}")
        self.con.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        self.con.execute(f"CREATE SCHEMA {schema}")

    def set_variables(self, values: Mapping[str, Any]) -> None:
        """Expose parameters to SQL files via ``getvariable('<name>')``."""
        for name, value in values.items():
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                raise ValueError(f"invalid SQL variable name {name!r}")
            self.con.execute(f"SET VARIABLE {name} = ?", [value])
            self.variables[name] = value

    # -- queries ---------------------------------------------------------
    def execute(self, sql: str, params: list[Any] | None = None) -> duckdb.DuckDBPyConnection:
        return self.con.execute(sql, params or [])

    def fetchall(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        return self.con.execute(sql, params or []).fetchall()

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        row = self.con.execute(sql, params or []).fetchone()
        return None if row is None else row[0]

    def table_exists(self, schema: str, table: str) -> bool:
        return bool(self.scalar(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
            [schema, table],
        ))

    def list_tables(self, schema: str) -> list[str]:
        rows = self.fetchall(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = ? ORDER BY table_name",
            [schema],
        )
        return [r[0] for r in rows]

    def columns(self, schema: str, table: str) -> list[tuple[str, str]]:
        """(column_name, data_type) in ordinal order."""
        return [
            (r[0], r[1])
            for r in self.fetchall(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position",
                [schema, table],
            )
        ]

    def row_count(self, schema: str, table: str) -> int:
        return int(self.scalar(f'SELECT count(*) FROM {schema}."{table}"'))

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.con.execute("BEGIN TRANSACTION")
        try:
            yield
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        else:
            self.con.execute("COMMIT")

    # -- SQL files ---------------------------------------------------------
    def execute_sql_file(self, path: Path) -> None:
        """Run every statement in a SQL file; wrap failures with the file name."""
        sql = path.read_text(encoding="utf-8")
        try:
            self.con.execute(sql)
        except duckdb.Error as exc:
            raise SqlExecutionError(f"{path.name}: {exc}") from exc


@contextmanager
def open_database(path: Path, read_only: bool = False) -> Iterator[Database]:
    """Context manager that always closes the connection (important on Windows file locks)."""
    db = Database(Path(path))
    db.connect(read_only=read_only)
    try:
        yield db
    finally:
        db.close()


def remove_database_files(path: Path) -> None:
    """Delete the DuckDB file and its write-ahead log for a full rebuild."""
    for candidate in (path, path.with_name(path.name + ".wal")):
        if candidate.exists():
            candidate.unlink()
            logger.info("removed %s", candidate)


SQL_TABLE_RE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TABLE|VIEW)\s+([a-z_]+)\.([a-z0-9_]+)", re.I)
SQL_SOURCE_RE = re.compile(r"\b(?:FROM|JOIN)\s+(bronze|silver|gold|discovery|prioritization)\.([a-z0-9_]+)", re.I)


def sql_files(directory: Path) -> list[Path]:
    """SQL files in execution order (file names start with a two-digit sequence number)."""
    if not directory.is_dir():
        raise DataPlatformError(f"SQL directory not found: {directory}")
    return sorted(p for p in directory.glob("*.sql") if p.is_file())


def created_tables(sql: str) -> list[str]:
    return [f"{s.lower()}.{t.lower()}" for s, t in SQL_TABLE_RE.findall(sql)]


def referenced_tables(sql: str) -> list[str]:
    return sorted({f"{s.lower()}.{t.lower()}" for s, t in SQL_SOURCE_RE.findall(sql)})
