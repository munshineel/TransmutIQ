"""Stage 1 Pydantic models: valid records pass, invalid records fail with clear errors."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from transmutiq.data_generation.stage1.config import GenerationConfig
from transmutiq.data_generation.stage1.identifiers import (
    corrupt_iban_checksum,
    format_iban,
    make_iban,
    make_vat_id,
)
from transmutiq.data_generation.stage1.models import (
    Approval,
    ApprovalOutcome,
    EscalationStatus,
    GoodsReceipt,
    GroundTruthRecord,
    Invoice,
    InvoiceLineItem,
    InvoicePaymentStatus,
    Payment,
    ProcessEvent,
    PurchaseOrderLineItem,
    Stage1Dataset,
    Supplier,
    SupplierMasterRecord,
    SupportTicket,
    vat_id_format_is_valid,
)
from transmutiq.data_generation.models import iban_is_valid


def _dump(record) -> dict:
    return record.model_dump()


# --- valid records ------------------------------------------------------------------
def test_generated_records_are_valid_models(stage1_small: Stage1Dataset) -> None:
    # Every record was validated on construction; re-validating the dump must succeed too.
    for name in ("suppliers", "invoices", "invoice_line_items", "purchase_orders", "goods_receipts",
                 "approvals", "payments", "emails", "support_tickets", "process_events", "planted_errors"):
        for rec in getattr(stage1_small, name)[:25]:
            assert type(rec).model_validate(_dump(rec)) == rec


# --- identifiers ----------------------------------------------------------------------
@pytest.mark.parametrize("country", ["DE", "AT", "NL", "FR", "IT", "PL", "CZ", "DK", "CH", "GB"])
def test_generated_identifiers_are_syntactically_valid(country: str) -> None:
    import random

    rng = random.Random(1)
    for _ in range(20):
        assert vat_id_format_is_valid(make_vat_id(rng, country), country)
        iban = make_iban(rng, country, "ABCD")
        assert iban_is_valid(iban) and iban.startswith(country)


def test_iban_corruption_and_formatting() -> None:
    good = "DE89370400440532013000"
    bad = corrupt_iban_checksum(good)
    assert len(bad) == len(good) and not iban_is_valid(bad)
    assert format_iban(good) == "DE89 3704 0044 0532 0130 00"


def test_vat_format_rejects_wrong_country_and_checksum() -> None:
    assert vat_id_format_is_valid("DE136695976", "DE")
    assert not vat_id_format_is_valid("DE136695977", "DE")  # checksum
    assert not vat_id_format_is_valid("ATU12345678", "DE")
    assert vat_id_format_is_valid("ATU12345678", "AT")


def test_supplier_rejects_invalid_identifiers(stage1_small: Stage1Dataset) -> None:
    data = _dump(stage1_small.suppliers[0])
    for field, value in [("iban", "DE00370400440532013000"), ("vat_id", "DE123"), ("bic", "XX"),
                         ("postal_code", "ABC"), ("supplier_id", "S-1"), ("contact_email", "a@real-domain.com")]:
        with pytest.raises(ValidationError):
            Supplier(**{**data, field: value})
    with pytest.raises(ValidationError, match="is_domestic"):
        Supplier(**{**data, "is_domestic": not data["is_domestic"]})


def test_master_record_allows_planted_gaps_but_not_garbage(stage1_small: Stage1Dataset) -> None:
    data = _dump(stage1_small.supplier_master_records[0])
    assert SupplierMasterRecord(**{**data, "iban": None, "vat_id": None}).iban is None
    assert SupplierMasterRecord(**{**data, "iban": "DE00123"}).iban == "DE00123"  # bad checksum representable
    with pytest.raises(ValidationError):
        SupplierMasterRecord(**{**data, "iban": "not an iban"})
    with pytest.raises(ValidationError):
        SupplierMasterRecord(**{**data, "last_changed_date": date(1990, 1, 1)})


# --- financial validation --------------------------------------------------------------
def test_invoice_financial_rules(stage1_small: Stage1Dataset) -> None:
    inv = stage1_small.invoices[0]
    data = _dump(inv)
    with pytest.raises(ValidationError, match="gross_amount"):
        Invoice(**{**data, "gross_amount": inv.gross_amount + 1})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "net_amount": Decimal("10.001")})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "currency": "USD"})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "unknown_field": 1})
    # business errors are allowed so they can be planted and detected later
    assert Invoice(**{**data, "vat_rate": Decimal("0.16")}).vat_rate == Decimal("0.16")
    assert Invoice(**{**data, "po_reference": None}).po_reference is None


def test_line_item_rules(stage1_small: Stage1Dataset) -> None:
    line = stage1_small.invoice_line_items[0]
    data = _dump(line)
    with pytest.raises(ValidationError):
        InvoiceLineItem(**{**data, "gross_amount": line.gross_amount + Decimal("0.01")})
    with pytest.raises(ValidationError):
        InvoiceLineItem(**{**data, "quantity": Decimal("0")})
    po_line = stage1_small.purchase_order_line_items[0]
    with pytest.raises(ValidationError, match="quantity"):  # NordWerk's own POs are always arithmetically right
        PurchaseOrderLineItem(**{**_dump(po_line), "net_amount": po_line.net_amount + 1,
                                 "gross_amount": po_line.gross_amount + 1})


def test_goods_receipt_quantities_must_balance(stage1_small: Stage1Dataset) -> None:
    data = _dump(stage1_small.goods_receipts[0])
    with pytest.raises(ValidationError, match="accepted"):
        GoodsReceipt(**{**data, "total_rejected_quantity": data["total_rejected_quantity"] + 1})


# --- date validation ---------------------------------------------------------------------
def test_invoice_date_rules(stage1_small: Stage1Dataset) -> None:
    data = _dump(stage1_small.invoices[0])
    with pytest.raises(ValidationError, match="due_date"):
        Invoice(**{**data, "due_date": date(2000, 1, 1)})
    with pytest.raises(ValidationError, match="received_date"):
        Invoice(**{**data, "received_date": date(2000, 1, 1)})


def test_status_consistency_rules(stage1_small: Stage1Dataset) -> None:
    paid = next(i for i in stage1_small.invoices if i.payment_status is InvoicePaymentStatus.PAID)
    with pytest.raises(ValidationError, match="payment_date"):
        Invoice(**{**_dump(paid), "payment_date": None})
    apr = stage1_small.approvals[0]
    with pytest.raises(ValidationError):
        Approval(**{**_dump(apr), "outcome": ApprovalOutcome.PENDING})
    with pytest.raises(ValidationError):
        Approval(**{**_dump(apr), "decided_at": datetime(2000, 1, 1), "escalation_status": EscalationStatus.NONE})
    ticket = next(t for t in stage1_small.support_tickets if t.closed_at is not None)
    with pytest.raises(ValidationError):
        SupportTicket(**{**_dump(ticket), "closed_at": None})


def test_payment_and_event_rules(stage1_small: Stage1Dataset) -> None:
    pay = _dump(stage1_small.payments[0])
    with pytest.raises(ValidationError):
        Payment(**{**pay, "amount": Decimal("0")})
    with pytest.raises(ValidationError):
        Payment(**{**pay, "payment_date": date(2000, 1, 1)})
    ev = _dump(next(e for e in stage1_small.process_events if e.exception_category is not None))
    with pytest.raises(ValidationError, match="exception_category"):
        ProcessEvent(**{**ev, "exception_category": None})


def test_ground_truth_lists_parse_from_csv_strings(stage1_small: Stage1Dataset) -> None:
    lab = next(g for g in stage1_small.planted_errors if g.related_entity_ids)
    data = _dump(lab)
    data["related_entity_ids"] = ";".join(lab.related_entity_ids)
    data["relevant_fields"] = ";".join(lab.relevant_fields)
    data["interacts_with"] = ""
    rebuilt = GroundTruthRecord(**data)
    assert rebuilt.related_entity_ids == lab.related_entity_ids and rebuilt.interacts_with == []


# --- configuration -----------------------------------------------------------------------
def test_config_defaults_and_validation() -> None:
    cfg = GenerationConfig()
    assert cfg.seed == 42 and cfg.invoices >= 500 and cfg.snapshot_date == cfg.period_end
    with pytest.raises(ValidationError, match="goods_receipts"):
        GenerationConfig(goods_receipts=10)
    with pytest.raises(ValidationError, match="period_end"):
        GenerationConfig(period_start=date(2026, 1, 1), period_end=date(2025, 1, 1))
    with pytest.raises(ValidationError, match="unknown error categories"):
        GenerationConfig(error_rates={"not_a_category": 0.1})
    with pytest.raises(ValidationError, match="invoices"):
        GenerationConfig(invoices=400)
