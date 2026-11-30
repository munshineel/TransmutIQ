"""Generation configuration for the Stage 1 NordWerk GmbH dataset.

All sizes, the seed, the date range and the planted-error rates live here, so the
generator itself contains no hardcoded dataset sizes. The configuration is
written into the manifest, which makes every dataset self-describing.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from transmutiq.data_generation.stage1.models import ErrorCategory

DEFAULT_SEED = 42

# Planted-error rates relative to the number of invoices (or suppliers for
# supplier-level categories, payments for payment-level ones). Each category is
# planted at least ``min_planted_per_category`` times. "Outcome" categories
# (delayed approval, rework loop, overdue invoice) are additionally produced as
# emergent consequences of the simulated process and labelled exhaustively.
DEFAULT_ERROR_RATES: dict[str, float] = {
    ErrorCategory.DUPLICATE_INVOICE.value: 0.020,
    ErrorCategory.INCORRECT_VAT_RATE.value: 0.015,
    ErrorCategory.INCORRECT_VAT_AMOUNT.value: 0.015,
    ErrorCategory.MISSING_PURCHASE_ORDER.value: 0.015,
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY.value: 0.015,
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH.value: 0.020,
    ErrorCategory.INVALID_IBAN.value: 0.010,
    ErrorCategory.MISSING_SUPPLIER_MASTER_DATA.value: 0.050,  # of suppliers
    ErrorCategory.DELAYED_APPROVAL.value: 0.035,
    ErrorCategory.REWORK_LOOP.value: 0.015,  # planted data-entry rework (more emerge)
    ErrorCategory.OVERDUE_INVOICE.value: 0.010,  # planted "stalled in inbox" (more emerge)
    ErrorCategory.INCORRECT_INVOICE_REFERENCE.value: 0.012,
    ErrorCategory.DUPLICATE_PAYMENT_REFERENCE.value: 0.010,  # of payments
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION.value: 0.012,
    ErrorCategory.MISSING_GOODS_RECEIPT.value: 0.012,
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS.value: 0.012,
}


class GenerationConfig(BaseModel):
    """Validated generation parameters. Same config + seed -> identical dataset."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int = Field(default=DEFAULT_SEED)
    suppliers: int = Field(default=120, ge=12, le=5000)
    employees: int = Field(default=30, ge=18, le=500)
    purchase_orders: int = Field(default=320, ge=10, le=50000)
    goods_receipts: int = Field(default=360, ge=5, le=100000)
    invoices: int = Field(default=720, ge=40, le=200000)
    emails: int = Field(default=420, ge=10, le=200000, description="target; event-driven mails may exceed it")
    support_tickets: int = Field(default=160, ge=5, le=100000, description="target; may be exceeded")
    period_start: date = Field(default=date(2025, 1, 1))
    period_end: date = Field(default=date(2026, 6, 30))
    goods_po_share: float = Field(default=0.6, gt=0.1, lt=0.95, description="share of POs for goods")
    domestic_supplier_share: float = Field(default=0.8, ge=0.5, le=1.0)
    error_rates: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_ERROR_RATES))
    min_planted_per_category: int = Field(default=3, ge=1, le=50)
    approval_sla_days: int = Field(default=5, ge=1, le=30)
    price_tolerance: Decimal = Field(default=Decimal("0.02"), ge=0, le=Decimal("0.2"))
    sample_documents: int = Field(default=12, ge=0, le=200)

    @model_validator(mode="after")
    def _check(self) -> GenerationConfig:
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        if (self.period_end - self.period_start).days < 120:
            raise ValueError("the date range must cover at least 120 days")
        unknown = set(self.error_rates) - {c.value for c in ErrorCategory}
        if unknown:
            raise ValueError(f"unknown error categories in error_rates: {sorted(unknown)}")
        if any(not 0 <= r <= 0.2 for r in self.error_rates.values()):
            raise ValueError("error rates must be between 0 and 0.2")
        goods_pos = self.n_goods_pos
        service_pos = self.purchase_orders - goods_pos
        if goods_pos < 1 or service_pos < 1:
            raise ValueError("need at least one goods PO and one services PO")
        if self.goods_receipts < goods_pos:
            raise ValueError(
                f"goods_receipts ({self.goods_receipts}) must be >= number of goods POs ({goods_pos}); "
                "every goods PO receives at least one delivery"
            )
        reserved = self.goods_receipts + service_pos + self.n_planted(ErrorCategory.DUPLICATE_INVOICE) \
            + self.n_planted(ErrorCategory.MISSING_PURCHASE_ORDER) + self.n_planted(ErrorCategory.MISSING_GOODS_RECEIPT)
        if self.invoices < reserved:
            raise ValueError(
                f"invoices ({self.invoices}) too small: need >= goods_receipts + services POs + "
                f"planted duplicates/missing-PO/missing-GR invoices = {reserved}"
            )
        return self

    # --- derived sizes -------------------------------------------------
    @property
    def n_goods_pos(self) -> int:
        return round(self.purchase_orders * self.goods_po_share)

    @property
    def snapshot_date(self) -> date:
        """'Today' inside the synthetic world: statuses are computed as of this date."""
        return self.period_end

    def n_planted(self, category: ErrorCategory, base: int | None = None) -> int:
        """Number of planted instances for ``category`` relative to ``base`` (default: invoices)."""
        rate = self.error_rates.get(category.value, 0.0)
        if rate == 0:
            return 0
        if base is None:
            base = self.invoices
        return max(self.min_planted_per_category, round(rate * base))

    def as_manifest(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


SMALL_PROFILE: dict[str, Any] = {
    "suppliers": 30,
    "employees": 25,
    "purchase_orders": 60,
    "goods_receipts": 50,
    "invoices": 160,
    "emails": 80,
    "support_tickets": 40,
    "min_planted_per_category": 2,
    "sample_documents": 4,
}
