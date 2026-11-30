"""Helpers shared by the Stage 3 (process discovery) tests."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from tests.stage2_support import ROOT, make_settings
from transmutiq.discovery.models import EventCandidate, SourceRecord, SourceType
from transmutiq.discovery.pipeline import DiscoveryOptions, DiscoveryRunResult, run_discovery
from transmutiq.discovery.sources import ReferenceData

EXTRACTED_AT = datetime(2026, 1, 1, 12, 0, 0)


@dataclass
class DiscoveryRun:
    root: Path
    db_path: Path
    output_dir: Path
    result: DiscoveryRunResult

    def rows(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        con = duckdb.connect(str(self.db_path), read_only=True)
        try:
            return con.execute(sql, params or []).fetchall()
        finally:
            con.close()

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        return self.rows(sql, params)[0][0]


def copy_warehouse(src_db: Path, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    db = root / "wh.duckdb"
    shutil.copyfile(src_db, db)
    return db


def run_mock_discovery(db_path: Path, output_dir: Path, *, project_root: Path = ROOT, provider: Any = None,
                       **options: Any) -> DiscoveryRunResult:
    opts = DiscoveryOptions(mock=options.pop("mock", True), db_path=db_path, output_dir=output_dir,
                            sql_dir=ROOT / "sql", **options)
    return run_discovery(opts, make_settings(project_root), provider=provider)


def record(text: str = "Bitte um Zahlungsstatus der Rechnung RE-2024-0001.", *,
           source_type: SourceType = SourceType.EMAIL, record_id: str = "EM-000001", direction: str = "inbound",
           ts: datetime | None = datetime(2024, 3, 5, 9, 30), invoice_id: str | None = "INV-000001",
           supplier_id: str | None = "SUP-001", **extra: Any) -> SourceRecord:
    return SourceRecord(source_type=source_type, source_record_id=record_id, record_timestamp=ts,
                        direction=direction if source_type is SourceType.EMAIL else None, body=text,
                        related_invoice_id=invoice_id, related_supplier_id=supplier_id, **extra)


def candidate(**overrides: Any) -> EventCandidate:
    data: dict[str, Any] = {
        "activity": "Payment status requested", "timestamp_basis": "communication_time", "stated_date": None,
        "stated_time": None, "invoice_number": None, "purchase_order_number": None, "outcome": "requested",
        "exception_category": None, "confidence": 0.9, "evidence": "Bitte um Zahlungsstatus",
    }
    data.update(overrides)
    return EventCandidate(**data)


def reference() -> ReferenceData:
    return ReferenceData(
        invoice_case={"INV-000001": "CASE-000001", "INV-000002": "CASE-000002", "INV-000003": "CASE-000003",
                      "INV-000004": "CASE-000004"},
        invoice_supplier={"INV-000001": "SUP-001", "INV-000002": "SUP-002", "INV-000003": "SUP-002",
                          "INV-000004": "SUP-001"},
        invoices_by_number={"RE20240001": [("INV-000001", "SUP-001")],
                            "RE20240002": [("INV-000002", "SUP-002")],
                            "RE20240004": [("INV-000004", "SUP-001")],
                            "DUP1": [("INV-000002", "SUP-002"), ("INV-000003", "SUP-002")]},
        employees_by_name={"anna schmidt": ["EMP-001"]},
        employee_role={"EMP-001": "AP Clerk"},
        employee_department={"EMP-001": "DEP-AP"},
        department_name={"DEP-AP": "Accounts Payable"},
        snapshot_end=datetime(2024, 12, 31, 23, 59),
    )
