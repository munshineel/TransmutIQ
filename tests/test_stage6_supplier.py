"""Stage 6 supplier verification: identity, status, vendor master, VAT IDs and IBAN checks."""

from __future__ import annotations

import random

import pytest

from tests.stage6_support import (
    IBAN_1,
    IBAN_1_NEW,
    IBAN_AT,
    VAT_1,
    VAT_AT,
    assess,
    finding,
    line,
    make_input,
    make_ref,
    rules,
)
from transmutiq.agents.schemas import Decision, InputSource
from transmutiq.agents.supplier_verification import iban_problem, vat_id_problem
from transmutiq.data_generation.stage1.identifiers import corrupt_iban_checksum, make_vat_id


# --- IBAN checksum (ISO 13616) ----------------------------------------------------------------------------
@pytest.mark.parametrize("iban", ["DE89370400440532013000", "GB82WEST12345698765432", "AT611904300234573201",
                                  "de89 3704 0044 0532 0130 00"])
def test_valid_ibans_pass(iban: str) -> None:
    assert iban_problem(iban) is None


@pytest.mark.parametrize("iban,reason", [
    ("DE89370400440532013001", "mod-97"), ("DE8937040044053201300", "length"), ("XX", "structure"),
    ("", "missing"), (None, "missing"), ("DE89-3704", "structure")])
def test_invalid_ibans_fail_with_reason(iban: str | None, reason: str) -> None:
    problem = iban_problem(iban)
    assert problem is not None and reason in problem


def test_corrupted_checksum_is_detected() -> None:
    assert iban_problem(corrupt_iban_checksum(IBAN_1)) is not None


# --- VAT IDs: country formats, German check digit, no German assumption ------------------------------------
def test_vat_formats_by_country() -> None:
    assert vat_id_problem(VAT_1) is None
    assert vat_id_problem(VAT_AT) is None
    assert vat_id_problem("ATU12345678") is None
    assert vat_id_problem("NL123456789B01") is None
    assert vat_id_problem("FRAB123456789") is None
    assert "check digit" in vat_id_problem(VAT_1[:-1] + str((int(VAT_1[-1]) + 1) % 10))
    assert "format" in vat_id_problem("ATU1234")
    assert "unknown" in vat_id_problem("ZZ123")


def test_foreign_supplier_is_not_held_to_german_rules() -> None:
    inv = make_input(supplier_id="SUP-0003", name="Alpen Logistik GmbH", vat=VAT_AT, iban=IBAN_AT, rate="0",
                     vat_amount="0.00", net="500.00", gross="500.00", po="4500000003", delivery_note="LS-3",
                     lines=[line(1, "50", "10.00", rate="0")])
    a = assess(inv)
    assert not rules(a) & {"SUPPLIER_VAT_ID_FORMAT_INVALID", "FIN_VAT_RATE_UNEXPECTED", "SUPPLIER_VAT_ID_MISMATCH"}
    assert a.decision.decision is Decision.APPROVE_SIMULATED


# --- identity and status -----------------------------------------------------------------------------------
def test_unknown_supplier_id_is_critical() -> None:
    a = assess(make_input(supplier_id="SUP-9999"))
    f = finding(a, "SUPPLIER_UNKNOWN")
    assert f.critical_control and a.decision.decision is Decision.ESCALATE_TO_HUMAN
    assert a.decision.decision_rule == "critical_control_failed"


def test_inactive_and_blocked_suppliers() -> None:
    inactive = assess(make_input(supplier_id="SUP-0004"))
    assert "SUPPLIER_INACTIVE" in rules(inactive) and inactive.decision.decision is not Decision.APPROVE_SIMULATED
    blocked = assess(make_input(supplier_id="SUP-0005"))
    assert "SUPPLIER_BLOCKED" in rules(blocked) and blocked.decision.decision is Decision.ESCALATE_TO_HUMAN


def test_payment_block_and_missing_master_record() -> None:
    a = assess(make_input(), make_ref(master_changes={"SUP-0001": {"payment_block": True}}))
    assert "SUPPLIER_PAYMENT_BLOCK" in rules(a)
    ref = make_ref()
    del ref.masters["SUP-0001"]
    assert "SUPPLIER_MASTER_RECORD_MISSING" in rules(assess(make_input(), ref))


@pytest.mark.parametrize("change,label", [({"vat_id": None}, "VAT ID"), ({"iban": None}, "IBAN"),
                                          ({"payment_terms_code": None}, "payment terms")])
def test_incomplete_master_data(change: dict, label: str) -> None:
    a = assess(make_input(), make_ref(master_changes={"SUP-0001": change}))
    f = finding(a, "SUPPLIER_MASTER_DATA_INCOMPLETE")
    assert label in f.explanation and f.blocks_approval


def test_foreign_master_without_bic_is_incomplete() -> None:
    inv = make_input(supplier_id="SUP-0003", name="Alpen Logistik GmbH", vat=VAT_AT, iban=IBAN_AT, rate="0",
                     vat_amount="0.00", net="500.00", gross="500.00", po="4500000003", delivery_note="LS-3",
                     lines=[line(1, "50", "10.00", rate="0")])
    a = assess(inv, make_ref(master_changes={"SUP-0003": {"bic": None}}))
    assert "BIC" in finding(a, "SUPPLIER_MASTER_DATA_INCOMPLETE").explanation


# --- bank details -----------------------------------------------------------------------------------------
def test_changed_iban_on_invoice_is_critical_and_masked() -> None:
    a = assess(make_input(iban=IBAN_1_NEW))
    f = finding(a, "INVOICE_IBAN_MISMATCH")
    assert f.critical_control and f.severity.value == "critical"
    assert a.decision.decision is Decision.ESCALATE_TO_HUMAN
    assert IBAN_1_NEW not in (f.observed_value or "") and f.observed_value.endswith(IBAN_1_NEW[-4:])


def test_invalid_invoice_iban_is_not_also_a_mismatch() -> None:
    a = assess(make_input(iban=corrupt_iban_checksum(IBAN_1)))
    assert "INVOICE_IBAN_INVALID" in rules(a) and "INVOICE_IBAN_MISMATCH" not in rules(a)


def test_master_iban_invalid_and_unverified_bank_change() -> None:
    bad = assess(make_input(), make_ref(master_changes={"SUP-0001": {"iban": corrupt_iban_checksum(IBAN_1)}}))
    assert "SUPPLIER_MASTER_IBAN_INVALID" in rules(bad) and bad.decision.decision is Decision.ESCALATE_TO_HUMAN
    changed = assess(make_input(), make_ref(master_changes={"SUP-0001": {"iban": IBAN_1_NEW}}))
    assert {"SUPPLIER_BANK_DETAILS_CHANGED", "INVOICE_IBAN_MISMATCH"} <= rules(changed)


def test_missing_invoice_iban_is_low_risk() -> None:
    a = assess(make_input(iban=None))
    assert finding(a, "INVOICE_IBAN_MISSING").blocks_approval is False


# --- name, VAT ID, currency -------------------------------------------------------------------------------
def test_name_vat_and_currency_mismatches() -> None:
    a = assess(make_input(name="Muster Antriebstechnik GmbH & Co. KG"))
    f = finding(a, "SUPPLIER_NAME_MISMATCH")
    assert f.expected_value == "Muster Antriebstechnik GmbH"
    assert "SUPPLIER_NAME_MISMATCH" not in rules(assess(make_input(name="MUSTER  Antriebstechnik GmbH")))
    other = make_vat_id(random.Random(99), "DE")
    assert "SUPPLIER_VAT_ID_MISMATCH" in rules(assess(make_input(vat=other)))
    assert "SUPPLIER_VAT_ID_MISSING" in rules(assess(make_input(vat=None)))
    assert "SUPPLIER_CURRENCY_MISMATCH" in rules(assess(make_input(currency="USD")))


def test_master_data_is_never_modified() -> None:
    ref = make_ref()
    before = {k: dict(v) for k, v in ref.masters.items()}
    assess(make_input(iban=IBAN_1_NEW, name="Other GmbH"), ref)
    assert ref.masters == before


# --- documents: identity from VAT ID / IBAN / name ----------------------------------------------------------
def doc(**kw):  # type: ignore[no-untyped-def]
    kw.setdefault("supplier_id", None)
    return make_input("DOC-1", source=InputSource.STAGE5_DOCUMENT, received=None, **kw)


def test_document_identity_resolution() -> None:
    assert assess(doc()).supplier_id == "SUP-0001"
    by_iban = assess(doc(vat=None))
    assert by_iban.supplier_id == "SUP-0001" and "SUPPLIER_IDENTITY_UNCERTAIN" not in rules(by_iban)
    by_name = assess(doc(vat=None, iban=None))
    assert by_name.supplier_id == "SUP-0001" and "SUPPLIER_IDENTITY_UNCERTAIN" in rules(by_name)
    unknown = assess(doc(vat=None, iban=None, name="Völlig Unbekannt AG"))
    assert unknown.supplier_id is None and "SUPPLIER_UNKNOWN" in rules(unknown)


def test_document_identity_conflict_is_critical() -> None:
    from tests.stage6_support import IBAN_2
    a = assess(doc(iban=IBAN_2))  # VAT ID of SUP-0001, IBAN of SUP-0002
    assert "SUPPLIER_IDENTITY_CONFLICT" in rules(a) and a.decision.decision is Decision.ESCALATE_TO_HUMAN
    assert a.supplier_id == "SUP-0001"
