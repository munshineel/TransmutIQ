"""Reusable data quality framework.

Every check produces one :class:`QualityResult` with the dataset, check name,
severity, description, affected record count, affected record identifiers and
execution timestamp. Checks belong to one of two categories:

* ``technical_defect`` - the pipeline or the source *structure* is broken
  (duplicate keys, failed type casts, missing required values, broken hard
  references, count mismatches). Expected to be zero. A failing check with
  severity ``high`` or ``critical`` blocks the pipeline.
* ``business_anomaly`` - the data is structurally sound but describes a
  business problem that AP must handle (wrong VAT, invalid IBAN, duplicate
  invoice, price variance, missing goods receipt, ...). These are *expected*
  in the synthetic NordWerk data, are preserved in Silver and are reported,
  never corrected and never blocking.

Results are stored in ``metadata.data_quality_results`` and written as a
machine-readable JSON report plus a Markdown summary.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.config.logging_config import get_logger
from transmutiq.data_platform.database import Database, DataPlatformError

logger = get_logger(__name__)

MAX_REPORTED_IDS = 500


class CheckCategory(str, Enum):
    TECHNICAL_DEFECT = "technical_defect"
    BUSINESS_ANOMALY = "business_anomaly"


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


BLOCKING_SEVERITIES = frozenset({Severity.HIGH, Severity.CRITICAL})


@dataclass(frozen=True)
class QualityCheck:
    """A SQL check: ``sql`` returns one row per affected record, first column = record identifier."""

    check_id: str
    layer: str
    dataset: str
    name: str
    category: CheckCategory
    severity: Severity
    description: str
    sql: str


@dataclass
class QualityResult:
    check_id: str
    layer: str
    dataset: str
    name: str
    category: CheckCategory
    severity: Severity
    description: str
    affected_count: int
    affected_ids: list[str] = field(default_factory=list)
    execution_id: str = ""
    executed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    @property
    def status(self) -> str:
        if self.affected_count == 0:
            return "pass"
        return "fail" if self.category is CheckCategory.TECHNICAL_DEFECT else "flagged"

    @property
    def blocking(self) -> bool:
        return (self.category is CheckCategory.TECHNICAL_DEFECT and self.affected_count > 0
                and self.severity in BLOCKING_SEVERITIES)

    def to_dict(self, max_ids: int = MAX_REPORTED_IDS) -> dict[str, Any]:
        d = asdict(self)
        d["category"] = self.category.value
        d["severity"] = self.severity.value
        d["status"] = self.status
        d["blocking"] = self.blocking
        d["executed_at"] = self.executed_at.isoformat(timespec="seconds")
        d["affected_ids"] = self.affected_ids[:max_ids]
        d["affected_ids_truncated"] = len(self.affected_ids) > max_ids
        return d


def make_result(*, check_id: str, layer: str, dataset: str, name: str, category: CheckCategory,
                severity: Severity, description: str, affected_ids: list[str],
                execution_id: str) -> QualityResult:
    return QualityResult(check_id=check_id, layer=layer, dataset=dataset, name=name, category=category,
                         severity=severity, description=description, affected_count=len(affected_ids),
                         affected_ids=[str(i) for i in affected_ids], execution_id=execution_id)


class QualityCheckError(DataPlatformError):
    """A quality check's SQL could not be executed (this is itself a technical defect)."""


def run_check(db: Database, check: QualityCheck, execution_id: str) -> QualityResult:
    try:
        rows = db.con.execute(check.sql).fetchall()
    except duckdb.Error as exc:
        raise QualityCheckError(f"quality check {check.check_id} failed to execute: {exc}") from exc
    ids = sorted({"" if r[0] is None else str(r[0]) for r in rows})
    return make_result(check_id=check.check_id, layer=check.layer, dataset=check.dataset, name=check.name,
                       category=check.category, severity=check.severity, description=check.description,
                       affected_ids=ids, execution_id=execution_id)


def run_checks(db: Database, checks: Iterable[QualityCheck], execution_id: str) -> list[QualityResult]:
    results = [run_check(db, c, execution_id) for c in checks]
    failed = [r for r in results if r.status == "fail"]
    flagged = [r for r in results if r.status == "flagged"]
    logger.info("ran %d quality checks: %d technical failures, %d business anomaly checks with findings",
                len(results), len(failed), len(flagged))
    return results


QUALITY_DDL = """
CREATE TABLE IF NOT EXISTS metadata.data_quality_results (
    execution_id   VARCHAR NOT NULL,
    check_id       VARCHAR NOT NULL,
    layer          VARCHAR NOT NULL,
    dataset        VARCHAR NOT NULL,
    check_name     VARCHAR NOT NULL,
    check_category VARCHAR NOT NULL,
    severity       VARCHAR NOT NULL,
    description    VARCHAR NOT NULL,
    affected_count BIGINT NOT NULL,
    affected_ids   VARCHAR[],
    status         VARCHAR NOT NULL,
    blocking       BOOLEAN NOT NULL,
    executed_at    TIMESTAMP NOT NULL
);
"""


def record_results(db: Database, results: list[QualityResult]) -> None:
    db.execute(QUALITY_DDL)
    db.con.executemany(
        "INSERT INTO metadata.data_quality_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [[r.execution_id, r.check_id, r.layer, r.dataset, r.name, r.category.value, r.severity.value,
          r.description, r.affected_count, r.affected_ids, r.status, r.blocking, r.executed_at]
         for r in results],
    )


def overall_status(results: list[QualityResult]) -> str:
    """FAIL if a blocking technical defect exists, WARN for non-blocking technical defects, else PASS."""
    if any(r.blocking for r in results):
        return "FAIL"
    if any(r.status == "fail" for r in results):
        return "WARN"
    return "PASS"


def summarize(results: list[QualityResult]) -> dict[str, Any]:
    by_cat = Counter((r.category.value, r.status) for r in results)
    return {
        "overall_status": overall_status(results),
        "checks_total": len(results),
        "technical_checks": sum(1 for r in results if r.category is CheckCategory.TECHNICAL_DEFECT),
        "technical_failures": by_cat[(CheckCategory.TECHNICAL_DEFECT.value, "fail")],
        "blocking_failures": sum(1 for r in results if r.blocking),
        "business_checks": sum(1 for r in results if r.category is CheckCategory.BUSINESS_ANOMALY),
        "business_checks_with_findings": by_cat[(CheckCategory.BUSINESS_ANOMALY.value, "flagged")],
        "business_anomaly_records": sum(r.affected_count for r in results
                                        if r.category is CheckCategory.BUSINESS_ANOMALY),
    }


def write_report(results: list[QualityResult], directory: Path, context: dict[str, Any]) -> tuple[Path, Path]:
    """Write ``data_quality_report.json`` (machine-readable) and ``data_quality_report.md``."""
    directory.mkdir(parents=True, exist_ok=True)
    summary = summarize(results)
    payload = {
        "report": "TransmutIQ data quality report",
        "disclaimer": "Synthetic data for the fictional NordWerk GmbH. Ground-truth labels are not used.",
        **context,
        "summary": summary,
        "checks": [r.to_dict() for r in sorted(results, key=lambda r: (r.layer, r.category.value, r.check_id))],
    }
    json_path = directory / "data_quality_report.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
                         encoding="utf-8", newline="\n")

    lines = [
        "# TransmutIQ data quality report",
        "",
        "Synthetic data for the fictional NordWerk GmbH. Ground-truth labels are not used.",
        "",
        f"* Execution: `{context.get('execution_id', '')}`",
        f"* Generated at (UTC): {context.get('generated_at', '')}",
        f"* Overall status: **{summary['overall_status']}**",
        f"* Technical checks: {summary['technical_checks']} ({summary['technical_failures']} failed, "
        f"{summary['blocking_failures']} blocking)",
        f"* Business anomaly checks: {summary['business_checks']} "
        f"({summary['business_checks_with_findings']} with findings, "
        f"{summary['business_anomaly_records']} flagged records)",
        "",
        "Business anomalies are expected findings in the data (preserved, not corrected). "
        "Technical defects indicate a pipeline or source-structure problem.",
        "",
    ]
    for category in CheckCategory:
        subset = [r for r in results if r.category is category]
        lines += [f"## {category.value.replace('_', ' ').title()}s", "",
                  "| Layer | Dataset | Check | Severity | Affected | Status |", "|---|---|---|---|---:|---|"]
        for r in sorted(subset, key=lambda r: (r.layer, r.dataset, r.name)):
            lines.append(f"| {r.layer} | {r.dataset} | {r.name} | {r.severity.value} | {r.affected_count} | "
                         f"{r.status} |")
        lines.append("")
    md_path = directory / "data_quality_report.md"
    md_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return json_path, md_path
