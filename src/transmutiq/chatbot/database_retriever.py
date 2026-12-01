"""Read-only execution of whitelisted query templates against the DuckDB warehouse.

Safety layers (each tested):

1. The database path must not lie inside a protected directory (the protected evaluation-label folder, see ``Settings.protected_dirs``).
2. The connection is opened ``read_only=True`` with ``enable_external_access=false`` and ``lock_configuration``,
   so no statement can write, attach other databases or read files (the evaluation-label CSV/Parquet files included)
   — even if a template were wrong.
3. Only templates from :data:`TEMPLATES` can run, by name; parameters are validated and bound, never formatted
   into SQL. Unknown template names, missing or extra parameters are rejected before DuckDB sees anything.
4. Every query is interrupted after ``timeout_seconds`` and returns at most the template's ``max_rows``.
5. Database errors become :class:`RetrievalError` with a short, credential-free category.

A short-lived connection is opened per question, so the chatbot never holds a lock on the warehouse.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.chatbot.query_templates import TEMPLATES, QueryTemplate
from transmutiq.chatbot.schemas import QueryResult
from transmutiq.config.data_access import assert_operational_path

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 10.0


class RetrievalError(RuntimeError):
    """A query could not be answered. ``kind`` is one of: missing_database, missing_table, invalid_parameter,
    unknown_template, timeout, database_error."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal | date | datetime | str | int | float | bool) or value is None:
        return value
    return str(value)


class DatabaseRetriever:
    """Runs whitelisted templates on a read-only DuckDB connection."""

    def __init__(self, db_path: Path, *, protected_dirs: tuple[Path, ...] = (),
                 timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.db_path = Path(db_path)
        assert_operational_path(self.db_path, protected_dirs)
        self.timeout_seconds = timeout_seconds
        self.executed: list[str] = []  # template names, for provenance and tests

    @contextmanager
    def connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        if not self.db_path.exists():
            raise RetrievalError("missing_database", f"database not found: {self.db_path.name}")
        try:
            con = duckdb.connect(str(self.db_path), read_only=True,
                                 config={"enable_external_access": False, "lock_configuration": True})
        except duckdb.Error as exc:
            raise RetrievalError("database_error", f"cannot open the database ({type(exc).__name__})") from exc
        try:
            yield con
        finally:
            con.close()

    def run(self, name: str, con: duckdb.DuckDBPyConnection | None = None, **params: Any) -> QueryResult:
        template = TEMPLATES.get(name)
        if template is None:
            raise RetrievalError("unknown_template", f"query template {name!r} is not whitelisted")
        bound = self._bind(template, params)
        if con is None:
            with self.connect() as own:
                return self._execute(own, template, bound)
        return self._execute(con, template, bound)

    @staticmethod
    def _bind(template: QueryTemplate, params: dict[str, Any]) -> dict[str, Any]:
        extra = set(params) - set(template.params)
        if extra:
            raise RetrievalError("invalid_parameter", f"unexpected parameters {sorted(extra)} for {template.name}")
        bound: dict[str, Any] = {}
        for key, spec in template.params.items():
            try:
                bound[key] = spec.validate(key, params.get(key))
            except ValueError as exc:
                raise RetrievalError("invalid_parameter", str(exc)) from exc
        return bound

    def _execute(self, con: duckdb.DuckDBPyConnection, template: QueryTemplate,
                 bound: dict[str, Any]) -> QueryResult:
        timer = threading.Timer(self.timeout_seconds, con.interrupt)
        timer.start()
        try:
            cursor = con.execute(template.sql, bound) if bound else con.execute(template.sql)
            columns = [d[0] for d in cursor.description]
            raw = cursor.fetchmany(template.max_rows + 1)
        except duckdb.CatalogException as exc:
            raise RetrievalError("missing_table", f"required table for {template.name} is missing") from exc
        except duckdb.InterruptException as exc:
            raise RetrievalError("timeout", f"query {template.name} exceeded {self.timeout_seconds}s") from exc
        except duckdb.Error as exc:
            logger.warning("query %s failed: %s", template.name, type(exc).__name__)
            raise RetrievalError("database_error", f"query {template.name} failed ({type(exc).__name__})") from exc
        finally:
            timer.cancel()
        self.executed.append(template.name)
        rows = [{c: _plain(v) for c, v in zip(columns, r, strict=True)} for r in raw[: template.max_rows]]
        return QueryResult(template=template.name, rows=rows, truncated=len(raw) > template.max_rows)
