"""Configuration of the Stage 8 before/after business-impact simulation.

Two kinds of values live here:

* **Inherited assumptions** — handling minutes per manual unit, the hourly labour cost, the realizable-savings
  factor and implementation / recurring costs are taken from the Stage 4 catalogue
  (:func:`transmutiq.prioritization.catalogue.default_config`) so that Stage 4 and Stage 8 never disagree.
* **Assisted-processing assumptions** — how much manual work remains when TransmutIQ is used (review minutes per
  agent decision, verification of PDF capture, the effect of e-mail drafts and the chatbot). These are planning
  assumptions, documented in docs/methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md, and editable in the
  application and via JSON.

Measured inputs (invoice population, recorded manual events, agent decisions and findings, formats, timestamps)
are never configured: they are read from the warehouse by :mod:`transmutiq.simulation.inputs`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

METHODOLOGY_VERSION = "8.0.0"

#: Stage 4 opportunities whose effect the simulation models (OPP-08 approval routing is outside the roadmap).
DEFAULT_IN_SCOPE = ("OPP-01", "OPP-02", "OPP-03", "OPP-04", "OPP-05", "OPP-06", "OPP-07")


class Minutes(BaseModel):
    """Assumed handling minutes per manual unit (inherited from the Stage 4 effort pools)."""

    model_config = ConfigDict(extra="forbid")

    registration: float = Field(6.0, ge=0, description="keying header data of one PDF/scanned invoice")
    supplier_identification: float = Field(2.0, ge=0, description="one manual vendor lookup")
    validation: float = Field(8.0, ge=0, description="one manual validation pass")
    po_matching: float = Field(5.0, ge=0, description="one manual two-way match")
    gr_matching: float = Field(4.0, ge=0, description="one manual goods-receipt match")
    exception_handling: float = Field(20.0, ge=0, description="one manual exception-handling event")
    supplier_correspondence: float = Field(12.0, ge=0, description="one supplier clarification e-mail")
    status_inquiry: float = Field(10.0, ge=0, description="one payment-status inquiry")
    approval_admin: float = Field(10.0, ge=0, description="one approval reminder or workflow ticket")


class AssistedAssumptions(BaseModel):
    """What remains manual with TransmutIQ (planning assumptions, not measurements)."""

    model_config = ConfigDict(extra="forbid")

    review_minutes_flag: float = Field(10.0, ge=0, description="human review of a FLAG_FOR_REVIEW invoice")
    review_minutes_escalate: float = Field(20.0, ge=0, description="human review of an ESCALATE_TO_HUMAN invoice")
    review_minutes_reject: float = Field(5.0, ge=0, description="confirming a REJECT_SIMULATED recommendation")
    pdf_verification_minutes: float = Field(1.5, ge=0, description="checking extracted fields of a digital PDF")
    scan_verification_minutes: float = Field(3.0, ge=0, description="checking OCR fields of a scanned invoice")
    pdf_capture_requires_verification: bool = Field(
        True, description="digital and scanned PDFs always get a human field check (conservative)")
    exception_effort_reduction: float = Field(
        0.4, ge=0, le=1, description="share of exception-handling time saved by agent findings and evidence")
    draft_time_reduction: float = Field(
        0.5, ge=0, le=1, description="share of e-mail writing time saved when an agent draft exists")
    chatbot_deflection_share: float = Field(
        0.5, ge=0, le=1, description="share of status inquiries answered by the chatbot without AP staff")
    automated_processing_hours: float = Field(
        0.5, ge=0, description="elapsed hours for automated capture, validation and matching")
    review_queue_hours: float = Field(
        24.0, ge=0, description="elapsed hours until a queued invoice is reviewed")


class FinancialSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str = "EUR"
    hourly_labour_cost: float = Field(45.0, ge=0)
    realizable_savings_factor: float = Field(0.5, ge=0, le=1)
    implementation_cost: float = Field(118_000.0, ge=0, description="one-off, sum of in-scope Stage 4 costs")
    annual_recurring_cost: float = Field(20_500.0, ge=0, description="per year, sum of in-scope Stage 4 costs")
    productive_hours_per_fte: float = Field(1600.0, gt=0)
    payback_horizon_months: float = Field(36.0, gt=0)
    in_scope_opportunities: tuple[str, ...] = DEFAULT_IN_SCOPE


class SimulationConfig(BaseModel):
    """Everything that influences a simulation result besides the measured warehouse data."""

    model_config = ConfigDict(extra="forbid")

    name: str = "default"
    methodology_version: str = METHODOLOGY_VERSION
    minutes: Minutes = Field(default_factory=Minutes)
    assisted: AssistedAssumptions = Field(default_factory=AssistedAssumptions)
    financial: FinancialSettings = Field(default_factory=FinancialSettings)
    volume_multiplier: float = Field(
        1.0, gt=0, le=100, description="hypothetical scaling of the measured volume (1.0 = as measured)")

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) > 60:
            raise ValueError("name must be 1-60 characters")
        return v

    def config_hash(self) -> str:
        payload = self.model_dump(mode="json", exclude={"name"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def load(cls, path: Path | None = None) -> SimulationConfig:
        if path is None:
            return default_config()
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def default_config() -> SimulationConfig:
    """Defaults with the minutes, labour cost, realizable factor and costs of the Stage 4 catalogue."""
    from transmutiq.prioritization.catalogue import default_config as stage4  # noqa: PLC0415

    s4 = stage4()
    pools = {p.pool_id: p.minutes_per_unit for p in s4.pools}

    def m(pool: str, fallback: float) -> float:
        v = pools.get(pool)
        return float(v) if v is not None else fallback

    minutes = Minutes(
        registration=m("P_REGISTRATION", 6.0), supplier_identification=m("P_SUPPLIER_ID", 2.0),
        validation=m("P_VALIDATION", 8.0), po_matching=m("P_PO_MATCHING", 5.0), gr_matching=m("P_GR_MATCHING", 4.0),
        exception_handling=m("P_EXCEPTION_HANDLING", 20.0),
        supplier_correspondence=m("P_SUPPLIER_CORRESPONDENCE", 12.0), status_inquiry=m("P_STATUS_INQUIRY", 10.0),
        approval_admin=m("P_APPROVAL_ADMIN", 10.0))
    in_scope = [o for o in s4.opportunities if o.enabled and o.opportunity_id in DEFAULT_IN_SCOPE]
    fin = FinancialSettings(
        currency=s4.financial.currency,
        hourly_labour_cost=float(s4.financial.hourly_labour_cost or 0.0),
        realizable_savings_factor=float(s4.financial.realizable_savings_factor),
        implementation_cost=float(sum(o.implementation_cost_eur or 0.0 for o in in_scope)),
        annual_recurring_cost=float(sum(o.recurring_cost_eur_per_year or 0.0 for o in in_scope)),
        productive_hours_per_fte=float(s4.financial.productive_hours_per_fte),
        payback_horizon_months=float(s4.financial.payback_horizon_months),
        in_scope_opportunities=tuple(o.opportunity_id for o in in_scope))
    return SimulationConfig(minutes=minutes, financial=fin)
