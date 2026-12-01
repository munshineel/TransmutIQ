"""Shared assessment context: the invoice, the operational reference data and the findings collected so far."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from transmutiq.agents.config import AgentConfig
from transmutiq.agents.repository import ReferenceData, Row
from transmutiq.agents.schemas import (
    AgentInvoiceInput,
    CheckResult,
    CheckStatus,
    Evidence,
    Finding,
    MatchResult,
)

CENT = Decimal("0.01")


def fmt(value: Any) -> str | None:
    """Stable text rendering for expected/observed values (Decimals keep their scale)."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def mask_iban(iban: str | None) -> str | None:
    """IBAN with all but the country code and the last four characters masked (for drafts and narratives)."""
    if not iban:
        return iban
    clean = iban.replace(" ", "")
    return clean[:2] + "*" * max(0, len(clean) - 6) + clean[-4:]


@dataclass
class AssessmentContext:
    cfg: AgentConfig
    ref: ReferenceData
    inv: AgentInvoiceInput
    processing_date: date
    history_key: tuple[date, str] | None = None   # operational replay: only records received before this key
    excluded_invoice_ids: set[str] = field(default_factory=set)  # e.g. the record a document is linked to
    supplier_id: str | None = None
    supplier: Row | None = None
    master: Row | None = None
    identity_method: str | None = None
    po: Row | None = None
    po_line_for: dict[int, Row] = field(default_factory=dict)
    po_earlier_quantity: dict[str, Decimal] = field(default_factory=dict)  # po_line_id -> qty invoiced before
    findings: list[Finding] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    matches: list[MatchResult] = field(default_factory=list)

    # ---------------------------------------------------------------------------------------------------
    def add(self, rule: str, explanation: str, *, expected: Any = None, observed: Any = None,
            evidence: list[Evidence] | None = None, field_name: str | None = None, line_number: int | None = None,
            related: list[str] | None = None, discriminator: str = "") -> Finding:
        spec = self.cfg.rule(rule)
        key = "|".join([self.inv.invoice_key, rule, field_name or "", str(line_number or ""), discriminator])
        finding = Finding(
            finding_id="F-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:14].upper(),
            invoice_key=self.inv.invoice_key, rule=rule, check=spec.check, title=spec.title,
            severity=spec.severity, expected_value=fmt(expected), observed_value=fmt(observed),
            explanation=explanation, evidence=evidence or [], recommended_action=spec.recommended_action,
            risk_points=spec.points, blocks_approval=spec.blocks_approval, critical_control=spec.critical_control,
            hard_reject=spec.hard_reject, rejectable=spec.rejectable, field_name=field_name,
            line_number=line_number, related_records=sorted(set(related or [])),
        )
        if not any(f.finding_id == finding.finding_id for f in self.findings):
            self.findings.append(finding)
        return finding

    def check(self, name: str, status: CheckStatus, detail: str, findings: list[Finding] | None = None) -> None:
        self.checks.append(CheckResult(check=name, status=status, detail=detail,
                                       finding_ids=[f.finding_id for f in findings or []]))

    def findings_since(self, start: int) -> list[Finding]:
        return self.findings[start:]

    def conclude(self, name: str, start: int, passed_detail: str, *, warning_only: bool = False) -> None:
        """Record a check as passed / failed / warning from the findings it added since ``start``."""
        new = self.findings_since(start)
        if not new:
            self.check(name, CheckStatus.PASSED, passed_detail)
            return
        blocking = any(f.blocks_approval for f in new)
        status = CheckStatus.FAILED if blocking and not warning_only else CheckStatus.WARNING
        self.check(name, status, "; ".join(sorted({f.rule for f in new})), new)

    def visible_invoices(self) -> list[Row]:
        """Recorded invoices the agent may compare against (history only during an operational replay)."""
        rows = self.ref.invoices
        if self.history_key is not None:
            rows = [r for r in rows if (r["received_date"], r["invoice_id"]) < self.history_key]
        return [r for r in rows if r["invoice_id"] not in self.excluded_invoice_ids
                and r["invoice_id"] != self.inv.recorded_invoice_id]
