"""Read the operational inputs of process discovery from the Stage 2 warehouse.

Only Silver tables of operational records are read: process events, e-mails,
support tickets, invoices, employees, departments and suppliers. No file is
opened here; the warehouse itself never contains evaluation labels (Stage 2,
ADR-024), and :data:`DISCOVERY_SOURCE_TABLES` is the complete list of inputs
(a test checks that the discovery code reads nothing else).
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from transmutiq.data_platform.database import Database, DataPlatformError
from transmutiq.discovery.models import SourceRecord, SourceType

#: Every warehouse table the discovery pipeline reads.
DISCOVERY_SOURCE_TABLES: tuple[str, ...] = (
    "silver.process_events", "silver.emails", "silver.support_tickets", "silver.invoices",
    "silver.employees", "silver.departments", "silver.suppliers", "silver.company",
)


class DiscoverySourceError(DataPlatformError):
    """The warehouse lacks a table discovery needs (run the Stage 2 pipeline first)."""


def require_sources(db: Database) -> None:
    missing = [t for t in DISCOVERY_SOURCE_TABLES if not db.table_exists(*t.split("."))]
    if missing:
        raise DiscoverySourceError(
            f"warehouse {db.path} lacks {missing}; build it first with: python scripts/run_data_pipeline.py")


def load_operational_events(db: Database) -> pd.DataFrame:
    """Recorded process events (one case per invoice), unchanged apart from Silver standardisation."""
    return db.execute(
        "SELECT event_id, case_id, invoice_id, supplier_id, activity, event_timestamp, department_id, employee_id, "
        "role, outcome, exception_category, source_system, description "
        "FROM silver.process_events ORDER BY case_id, event_timestamp, event_id").df()


def load_communication_records(db: Database) -> list[SourceRecord]:
    """All e-mails and support tickets, ordered by type and id (deterministic)."""
    records: list[SourceRecord] = []
    for row in db.fetchall(
            "SELECT email_id, sent_at, direction, sender_name, recipient_name, subject, body, language, "
            "department_id, related_invoice_id, related_supplier_id FROM silver.emails ORDER BY email_id"):
        records.append(SourceRecord(
            source_type=SourceType.EMAIL, source_record_id=row[0], record_timestamp=row[1], direction=row[2],
            sender_name=row[3], recipient_name=row[4], subject=row[5], body=row[6], language=row[7],
            department_id=row[8], related_invoice_id=row[9], related_supplier_id=row[10]))
    for row in db.fetchall(
            "SELECT ticket_id, created_at, closed_at, channel, requester_name, subject, description, resolution, "
            "department_id, assigned_employee_id, related_invoice_id, related_supplier_id, status "
            "FROM silver.support_tickets ORDER BY ticket_id"):
        records.append(SourceRecord(
            source_type=SourceType.SUPPORT_TICKET, source_record_id=row[0], record_timestamp=row[1], closed_at=row[2],
            channel=row[3], sender_name=row[4], subject=row[5], body=row[6], resolution=row[7], department_id=row[8],
            assigned_employee_id=row[9], related_invoice_id=row[10], related_supplier_id=row[11], status=row[12]))
    return records


def content_hash(record: SourceRecord) -> str:
    """SHA-256 over the fields an extractor sees; used for the extraction cache."""
    payload = "\x1f".join(str(v) for v in (
        record.source_type.value, record.source_record_id, record.record_timestamp, record.closed_at,
        record.direction, record.channel, record.sender_name, record.recipient_name, record.subject, record.body,
        record.resolution))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_invoice_number(value: str | None) -> str | None:
    """Same rule as Silver's invoice_number_normalized: upper case, letters and digits only."""
    if not value:
        return None
    norm = re.sub(r"[^A-Z0-9]", "", value.upper())
    return norm or None


@dataclass
class ReferenceData:
    """Operational lookups used to resolve extracted events (no inference, exact matches only)."""

    invoice_case: dict[str, str] = field(default_factory=dict)              # invoice_id -> case_id
    invoice_supplier: dict[str, str] = field(default_factory=dict)          # invoice_id -> supplier_id
    invoices_by_number: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # norm -> [(inv, sup)]
    employees_by_name: dict[str, list[str]] = field(default_factory=dict)   # "first last" (lower) -> [emp]
    employee_role: dict[str, str] = field(default_factory=dict)             # employee_id -> role
    employee_department: dict[str, str] = field(default_factory=dict)
    department_name: dict[str, str] = field(default_factory=dict)
    supplier_category: dict[str, str] = field(default_factory=dict)
    snapshot_end: datetime | None = None

    def resolve_invoice_number(self, number: str | None, supplier_id: str | None) -> tuple[str | None, str]:
        """Return (invoice_id, reason). Ambiguous or unknown numbers resolve to ``None``."""
        norm = normalize_invoice_number(number)
        if norm is None:
            return None, "no_number"
        matches = self.invoices_by_number.get(norm, [])
        if supplier_id:
            matches = [m for m in matches if m[1] == supplier_id]
        if not matches:
            return None, "unknown_number"
        if len(matches) > 1:
            return None, "ambiguous_number"
        return matches[0][0], "resolved"

    def employee_by_name(self, name: str | None) -> str | None:
        if not name:
            return None
        hits = self.employees_by_name.get(" ".join(name.split()).lower(), [])
        return hits[0] if len(hits) == 1 else None


def load_reference_data(db: Database) -> ReferenceData:
    ref = ReferenceData()
    for case_id, invoice_id in db.fetchall(
            "SELECT DISTINCT case_id, invoice_id FROM silver.process_events WHERE invoice_id IS NOT NULL"):
        ref.invoice_case[invoice_id] = case_id
    by_number: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for invoice_id, number_norm, supplier_id in db.fetchall(
            "SELECT invoice_id, invoice_number_normalized, supplier_id FROM silver.invoices ORDER BY invoice_id"):
        ref.invoice_supplier[invoice_id] = supplier_id
        if number_norm:
            by_number[number_norm].append((invoice_id, supplier_id))
    ref.invoices_by_number = dict(by_number)
    by_name: dict[str, list[str]] = defaultdict(list)
    for emp, first, last, role, dep in db.fetchall(
            "SELECT employee_id, first_name, last_name, role, department_id FROM silver.employees ORDER BY employee_id"):
        by_name[f"{first} {last}".lower()].append(emp)
        ref.employee_role[emp] = role
        ref.employee_department[emp] = dep
    ref.employees_by_name = dict(by_name)
    ref.department_name = dict(db.fetchall("SELECT department_id, name FROM silver.departments"))
    ref.supplier_category = dict(db.fetchall("SELECT supplier_id, category FROM silver.suppliers"))
    ref.snapshot_end = db.scalar(
        "SELECT CAST(snapshot_date AS TIMESTAMP) + INTERVAL 1 DAY - INTERVAL 1 SECOND FROM silver.company LIMIT 1")
    return ref
