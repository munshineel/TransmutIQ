"""Helpers for the Stage 7 chatbot tests."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.chatbot import InvoiceChatbot
from transmutiq.config.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = date(2026, 6, 30)


def settings_for() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def make_bot(db: Path, *, language: str | None = None, reference: date = SNAPSHOT, **kwargs: Any) -> InvoiceChatbot:
    return InvoiceChatbot(db, settings_for(), language=language, date_provider=lambda: reference, **kwargs)


def query(db: Path, sql: str, params: list[Any] | None = None) -> list[tuple]:
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(sql, params or []).fetchall()


def scalar(db: Path, sql: str, params: list[Any] | None = None) -> Any:
    return query(db, sql, params)[0][0]
