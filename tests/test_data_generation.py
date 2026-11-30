"""Synthetic data generator: volumes, Pydantic validation, ground truth, reproducibility."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from transmutiq.data_generation.generator import (
    COMPANY_NAME,
    NordWerkGenerator,
    load_dataset,
    main,
    write_dataset,
)
from transmutiq.data_generation.models import (
    ErrorType,
    Invoice,
    PurchaseOrder,
    Supplier,
    SupplierCategory,
    SyntheticDataset,
    german_vat_id_is_valid,
    iban_is_valid,
)
from transmutiq.data_generation.validation import (
    check_ground_truth,
    check_integrity,
    has_incorrect_vat,
)

ROOT = Path(__file__).resolve().parents[1]


# --- volumes ------------------------------------------------------------------------
def test_minimum_volumes(dataset: SyntheticDataset) -> None:
    counts = dataset.counts()
    assert counts["suppliers"] >= 10
    assert counts["invoices"] >= 20
    assert counts["purchase_orders"] > 0 and counts["goods_receipts"] > 0
    assert counts["process_events"] >= 5 * counts["invoices"]


def test_every_error_type_planted(dataset: SyntheticDataset) -> None:
    by_type = Counter(label.error_type for label in dataset.ground_truth)
    assert set(by_type) == set(ErrorType)
    assert all(n >= 2 for n in by_type.values())


def test_every_po_invoice_has_goods_receipt(dataset: SyntheticDataset) -> None:
    gr_pos = {g.po_number for g in dataset.goods_receipts}
    assert {p.po_number for p in dataset.purchase_orders} == gr_pos


# --- integrity & ground truth --------------------------------------------------------
def test_integrity(dataset: SyntheticDataset) -> None:
    assert check_integrity(dataset) == []


def test_ground_truth_consistency(dataset: SyntheticDataset) -> None:
    assert check_ground_truth(dataset) == []


def test_ground_truth_detects_tampering(dataset: SyntheticDataset) -> None:
    """The consistency check must fail if an unlabelled error is introduced."""
    clean = next(
        inv for inv in dataset.invoices
        if inv.invoice_id not in {g.invoice_id for g in dataset.ground_truth}
        and inv.invoice_id not in {g.related_id for g in dataset.ground_truth}
    )
    bad_vat = clean.vat_amount + Decimal("1.00")
    tampered = clean.model_copy(update={"vat_amount": bad_vat, "gross_amount": clean.net_amount + bad_vat})
    invoices = [tampered if i.invoice_id == clean.invoice_id else i for i in dataset.invoices]
    problems = check_ground_truth(dataset.model_copy(update={"invoices": invoices}))
    assert any(clean.invoice_id in p and "incorrect_vat" in p for p in problems)


def test_ground_truth_kept_out_of_operational_records(dataset: SyntheticDataset) -> None:
    for model in (Invoice, PurchaseOrder, Supplier):
        fields = set(model.model_fields)
        assert not fields & {"error_type", "is_error", "label", "ground_truth"}


def test_duplicates_point_to_originals(dataset: SyntheticDataset) -> None:
    by_id = {i.invoice_id: i for i in dataset.invoices}
    dups = [g for g in dataset.ground_truth if g.error_type is ErrorType.DUPLICATE_INVOICE]
    for label in dups:
        dup, original = by_id[label.invoice_id], by_id[label.related_id]
        assert dup.supplier_id == original.supplier_id
        assert dup.gross_amount == original.gross_amount
        assert dup.invoice_id != original.invoice_id


def test_delayed_approvals_exceed_threshold_and_others_do_not(dataset: SyntheticDataset) -> None:
    from transmutiq.data_generation.validation import DELAYED_APPROVAL_THRESHOLD, approval_wait

    delayed = {g.invoice_id for g in dataset.ground_truth if g.error_type is ErrorType.DELAYED_APPROVAL}
    for inv in dataset.invoices:
        wait = approval_wait(inv.invoice_id, dataset)
        assert wait is not None
        assert (wait > DELAYED_APPROVAL_THRESHOLD) == (inv.invoice_id in delayed)


# --- identifiers -------------------------------------------------------------------
def test_supplier_identifiers_are_valid(dataset: SyntheticDataset) -> None:
    for s in dataset.suppliers:
        assert german_vat_id_is_valid(s.vat_id)
        assert iban_is_valid(s.iban)
        assert s.iban.startswith("DE") and len(s.iban) == 22


def test_known_valid_identifiers() -> None:
    assert iban_is_valid("DE89370400440532013000")  # widely published example IBAN
    assert not iban_is_valid("DE89370400440532013001")
    assert german_vat_id_is_valid("DE136695976")  # published example USt-IdNr
    assert not german_vat_id_is_valid("DE136695977")


# --- Pydantic validation ------------------------------------------------------------
def _supplier_kwargs(**overrides: object) -> dict:
    base = dict(
        supplier_id="SUP-0001", name="Test GmbH", legal_form="GmbH", street="Weg 1",
        postal_code="28195", city="Bremen", vat_id="DE136695976", iban="DE89370400440532013000",
        category=SupplierCategory.MRO, payment_terms_days=30,
    )
    base.update(overrides)
    return base


def test_supplier_model_accepts_valid() -> None:
    assert Supplier(**_supplier_kwargs()).country == "DE"


@pytest.mark.parametrize(
    "field,value",
    [("vat_id", "DE123"), ("vat_id", "DE136695977"), ("iban", "DE00370400440532013000"),
     ("postal_code", "2819"), ("supplier_id", "S-1"), ("payment_terms_days", -1)],
)
def test_supplier_model_rejects_invalid(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        Supplier(**_supplier_kwargs(**{field: value}))


def test_invoice_model_rules(dataset: SyntheticDataset) -> None:
    inv = dataset.invoices[0]
    data = inv.model_dump()
    with pytest.raises(ValidationError):  # printed totals must add up
        Invoice(**{**data, "gross_amount": inv.gross_amount + 1})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "due_date": date(2000, 1, 1)})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "net_amount": Decimal("10.001")})
    with pytest.raises(ValidationError):
        Invoice(**{**data, "unexpected_field": 1})
    # a wrong VAT *rate* is a business error, so the model accepts it (detectable downstream)
    wrong_rate = Invoice(**{**data, "vat_rate": Decimal("0.16")})
    assert has_incorrect_vat(wrong_rate)


def test_purchase_order_amount_rule() -> None:
    with pytest.raises(ValidationError):
        PurchaseOrder(
            po_number="PO-000001", supplier_id="SUP-0001", order_date=date(2026, 1, 1),
            requester="x", cost_center="y", item_description="z",
            quantity=Decimal(2), unit_price=Decimal("10.00"), net_amount=Decimal("25.00"),
        )


# --- reproducibility and persistence -----------------------------------------------
def test_same_seed_same_data() -> None:
    a = NordWerkGenerator(seed=7).generate()
    b = NordWerkGenerator(seed=7).generate()
    assert a.model_dump() == b.model_dump()


def test_different_seed_different_data() -> None:
    a = NordWerkGenerator(seed=7).generate()
    b = NordWerkGenerator(seed=8).generate()
    assert a.model_dump() != b.model_dump()


@pytest.mark.parametrize("seed", [1, 2, 3, 42, 2026])
def test_ground_truth_consistent_across_seeds(seed: int) -> None:
    ds = NordWerkGenerator(seed=seed).generate()
    assert check_integrity(ds) == []
    assert check_ground_truth(ds) == []


def test_write_and_reload_round_trip(dataset: SyntheticDataset, tmp_path: Path) -> None:
    raw, gt = tmp_path / "raw", tmp_path / "gt"
    manifest = write_dataset(dataset, raw, gt)
    assert manifest["synthetic"] is True and manifest["company"] == COMPANY_NAME
    # labels are physically separated from operational data
    assert not (raw / "ground_truth_labels.csv").exists()
    assert (gt / "ground_truth_labels.csv").exists()
    for csv_file in raw.glob("*.csv"):
        header = csv_file.read_text(encoding="utf-8").splitlines()[0]
        assert "error_type" not in header
    reloaded = load_dataset(raw, gt)
    assert reloaded.model_dump() == dataset.model_dump()


def test_output_files_byte_identical(tmp_path: Path) -> None:
    for run in ("a", "b"):
        write_dataset(NordWerkGenerator(seed=42).generate(), tmp_path / run / "raw", tmp_path / run / "gt")
    for f in (tmp_path / "a" / "raw").iterdir():
        assert f.read_bytes() == (tmp_path / "b" / "raw" / f.name).read_bytes()


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--seed", "42", "--raw-dir", str(tmp_path / "r"), "--ground-truth-dir", str(tmp_path / "g")]) == 0
    assert "FICTIONAL" in capsys.readouterr().out


def test_committed_dataset_matches_generator() -> None:
    """The dataset checked into data/ must be exactly what seed 42 produces."""
    raw, gt = ROOT / "data" / "raw" / "stage0", ROOT / "data" / "ground_truth" / "stage0"
    if not (raw / "manifest.json").exists():
        pytest.skip("dataset not generated yet")
    manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
    committed = load_dataset(raw, gt)
    regenerated = NordWerkGenerator(seed=manifest["seed"]).generate()
    assert committed.model_dump() == regenerated.model_dump()
    assert manifest["synthetic"] is True
