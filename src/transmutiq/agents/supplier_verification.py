"""Supplier identification and verification against the supplier master (deterministic).

Identity: an operational record carries the ERP supplier id; a Stage 5 document is resolved by VAT ID and IBAN
(unique identifiers) and only then by legal name (exact, then similarity >= threshold, which always needs review).
Conflicting identifiers are a critical finding. Master data is compared, never changed.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from transmutiq.agents.context import AssessmentContext, mask_iban
from transmutiq.agents.repository import iban_key, normalize_name, vat_key
from transmutiq.agents.schemas import CheckStatus, Evidence
from transmutiq.data_generation.models import german_vat_check_digit, iban_is_valid
from transmutiq.document_intelligence.validation import IBAN_LENGTHS, VAT_ID_FORMATS

#: VAT ID prefixes that differ from the ISO country code.
VAT_PREFIX_COUNTRY = {"EL": "GR", "XI": "GB", "CHE": "CH"}


def iban_problem(iban: str | None) -> str | None:
    """None if the IBAN passes ISO 13616 (structure, national length, mod-97); otherwise the reason."""
    value = iban_key(iban)
    if not value:
        return "missing"
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", value):
        return "structure invalid"
    expected = IBAN_LENGTHS.get(value[:2])
    if expected is not None and len(value) != expected:
        return f"length {len(value)} instead of {expected} for {value[:2]}"
    if not iban_is_valid(value):
        return "mod-97 checksum fails"
    return None


def vat_id_problem(vat_id: str | None) -> str | None:
    """None if the VAT ID matches its country's format (German IDs also pass the ISO 7064 check digit)."""
    value = vat_key(vat_id)
    if not value:
        return "missing"
    prefix = "CHE" if value.startswith("CHE") else value[:2]
    pattern = VAT_ID_FORMATS.get("CH" if prefix == "CHE" else prefix)
    if pattern is None:
        return f"unknown VAT ID country prefix {prefix}"
    if not re.fullmatch(pattern, value):
        return f"does not match the {prefix} format"
    if prefix == "DE" and german_vat_check_digit(value[2:10]) != int(value[10]):
        return "German check digit (ISO 7064 MOD 11,10) fails"
    return None


def vat_country(vat_id: str | None) -> str | None:
    value = vat_key(vat_id)
    if not value:
        return None
    prefix = "CHE" if value.startswith("CHE") else value[:2]
    return VAT_PREFIX_COUNTRY.get(prefix, prefix)


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio()


def resolve_identity(ctx: AssessmentContext) -> None:
    inv, ref = ctx.inv, ctx.ref
    start = len(ctx.findings)
    erp_id = inv.supplier_id.text()
    if erp_id:
        if erp_id in ref.suppliers:
            ctx.supplier_id, ctx.identity_method = erp_id, "erp_supplier_id"
        else:
            ctx.add("SUPPLIER_UNKNOWN", f"Supplier id {erp_id} on the record is not in the supplier master.",
                    observed=erp_id, field_name="supplier_id",
                    evidence=[Evidence(source="silver.suppliers", detail={"supplier_id": erp_id})])
    else:
        vat, iban, name = vat_key(inv.supplier_vat_id.text()), iban_key(inv.supplier_iban.text()), inv.supplier_name.text()
        by_vat = ref.by_vat.get(vat, set()) if vat else set()
        by_iban = ref.by_iban.get(iban, set()) if iban else set()
        strong = by_vat | by_iban
        evidence = Evidence(source="silver.suppliers + silver.supplier_master_records",
                            detail={"vat_id_matches": sorted(by_vat), "iban_matches": sorted(by_iban)})
        if len(strong) == 1:
            ctx.supplier_id = next(iter(strong))
            ctx.identity_method = "vat_id" if by_vat else "iban"
        elif len(strong) > 1:
            chosen = sorted(by_vat)[0] if len(by_vat) == 1 else None
            ctx.add("SUPPLIER_IDENTITY_CONFLICT",
                    f"VAT ID and IBAN identify different suppliers ({', '.join(sorted(strong))}).",
                    observed=", ".join(sorted(strong)), evidence=[evidence], related=sorted(strong))
            if chosen:
                ctx.supplier_id, ctx.identity_method = chosen, "vat_id (conflicting iban)"
        else:
            exact = ref.by_name.get(normalize_name(name), set()) if name else set()
            if len(exact) == 1:
                ctx.supplier_id, ctx.identity_method = next(iter(exact)), "legal_name_exact"
            elif name:
                scored = sorted(((_similarity(name, s["legal_name"]), sid) for sid, s in ref.suppliers.items()),
                                reverse=True)
                if scored and scored[0][0] >= ctx.cfg.name_similarity_threshold:
                    ctx.supplier_id, ctx.identity_method = scored[0][1], f"name_similarity {scored[0][0]:.2f}"
            if ctx.supplier_id:
                ctx.add("SUPPLIER_IDENTITY_UNCERTAIN",
                        f"Supplier identified only by its name ({ctx.identity_method}); no VAT ID or IBAN on the "
                        "invoice matches the supplier master.", observed=name, field_name="supplier_name",
                        evidence=[evidence], related=[ctx.supplier_id])
            else:
                ctx.add("SUPPLIER_UNKNOWN", "No supplier in the master matches the VAT ID, IBAN or name.",
                        observed=name or vat or None, field_name="supplier_name", evidence=[evidence])
    if ctx.supplier_id:
        ctx.supplier = ref.suppliers[ctx.supplier_id]
        ctx.master = ref.masters.get(ctx.supplier_id)
    ctx.conclude("supplier_identity", start, f"identified as {ctx.supplier_id} by {ctx.identity_method}")


def verify_supplier(ctx: AssessmentContext) -> None:
    resolve_identity(ctx)
    if ctx.supplier is None:
        ctx.check("supplier_master_data", CheckStatus.NOT_EVALUABLE, "supplier not identified")
        ctx.check("supplier_bank_details", CheckStatus.NOT_EVALUABLE, "supplier not identified")
        ctx.check("supplier_vat_id", CheckStatus.NOT_EVALUABLE, "supplier not identified")
        return
    _status_and_master(ctx)
    _vat_id(ctx)
    _bank_details(ctx)


def _status_and_master(ctx: AssessmentContext) -> None:
    s, m, sid = ctx.supplier, ctx.master, ctx.supplier_id
    assert s is not None and sid is not None
    start = len(ctx.findings)
    src = Evidence(source="silver.suppliers", reference=sid, detail={"status": s["status"]})
    if s["status"] == "blocked":
        ctx.add("SUPPLIER_BLOCKED", f"Supplier {sid} has status 'blocked'.", expected="active", observed="blocked",
                evidence=[src], related=[sid])
    elif s["status"] != "active":
        ctx.add("SUPPLIER_INACTIVE", f"Supplier {sid} has status '{s['status']}'.", expected="active",
                observed=s["status"], evidence=[src], related=[sid])
    if m is None:
        ctx.add("SUPPLIER_MASTER_RECORD_MISSING", f"No vendor master record exists for {sid}.", related=[sid],
                evidence=[Evidence(source="silver.supplier_master_records", detail={"supplier_id": sid})])
    else:
        mev = Evidence(source="silver.supplier_master_records", reference=m["master_record_id"])
        if m.get("payment_block"):
            ctx.add("SUPPLIER_PAYMENT_BLOCK", f"Vendor master {m['master_record_id']} has a payment block.",
                    expected="no payment block", observed="payment block", evidence=[mev],
                    related=[m["master_record_id"]])
        missing = [label for label, value in (("VAT ID", m.get("vat_id")), ("IBAN", m.get("iban")),
                                              ("payment terms", m.get("payment_terms_code")))
                   if not (value and str(value).strip())]
        if (m.get("country") or s.get("country")) != ctx.cfg.domestic_country and not (m.get("bic") or "").strip():
            missing.append("BIC (foreign supplier)")
        if missing:
            ctx.add("SUPPLIER_MASTER_DATA_INCOMPLETE",
                    f"Vendor master {m['master_record_id']} lacks: {', '.join(missing)}.",
                    expected="complete vendor master", observed="missing " + ", ".join(missing), evidence=[mev],
                    related=[m["master_record_id"], sid])
        name = ctx.inv.supplier_name.text()
        accepted = [x for x in (m.get("legal_name"), s.get("legal_name"), s.get("trading_name")) if x]
        if name and accepted and normalize_name(name) not in {normalize_name(a) for a in accepted}:
            ctx.add("SUPPLIER_NAME_MISMATCH",
                    "The supplier name on the invoice differs from the legal name in the vendor master.",
                    expected=m.get("legal_name"), observed=name, field_name="supplier_name", evidence=[mev],
                    related=[m["master_record_id"]])
        address = ctx.inv.supplier_address.text()
        if address and m.get("postal_code") and str(m["postal_code"]) not in address:
            ctx.add("SUPPLIER_ADDRESS_MISMATCH", "The postal code of the vendor master address does not appear in "
                    "the supplier address on the invoice.", expected=f"{m['postal_code']} {m.get('city') or ''}",
                    observed=address, field_name="supplier_address", evidence=[mev])
    currency = ctx.inv.currency.text()
    expected_cur = (m or {}).get("currency") or s.get("currency")
    if currency and expected_cur and currency.upper() != str(expected_cur).upper():
        ctx.add("SUPPLIER_CURRENCY_MISMATCH", "The invoice currency differs from the supplier's agreed currency.",
                expected=expected_cur, observed=currency, field_name="currency", evidence=[src])
    ctx.conclude("supplier_master_data", start, "supplier active, vendor master complete and consistent")


def _vat_id(ctx: AssessmentContext) -> None:
    s, m = ctx.supplier, ctx.master or {}
    assert s is not None
    start = len(ctx.findings)
    vat = ctx.inv.supplier_vat_id.text()
    reference_vat = m.get("vat_id") or s.get("vat_id")
    source = "silver.supplier_master_records" if m.get("vat_id") else "silver.suppliers"
    if not vat:
        ctx.add("SUPPLIER_VAT_ID_MISSING", "The invoice shows no supplier VAT ID.", expected=reference_vat,
                field_name="supplier_vat_id")
    else:
        problem = vat_id_problem(vat)
        if problem:
            ctx.add("SUPPLIER_VAT_ID_FORMAT_INVALID", f"The VAT ID on the invoice is invalid: {problem}.",
                    observed=vat, field_name="supplier_vat_id")
        if reference_vat and vat_key(vat) != vat_key(reference_vat):
            ctx.add("SUPPLIER_VAT_ID_MISMATCH", "The VAT ID on the invoice differs from the vendor master.",
                    expected=reference_vat, observed=vat, field_name="supplier_vat_id",
                    evidence=[Evidence(source=source, reference=ctx.supplier_id)])
        country = vat_country(vat)
        supplier_country = m.get("country") or s.get("country")
        if not problem and country and supplier_country and country != supplier_country:
            ctx.add("SUPPLIER_VAT_ID_COUNTRY_MISMATCH",
                    f"The VAT ID country ({country}) differs from the supplier country ({supplier_country}).",
                    expected=supplier_country, observed=country, field_name="supplier_vat_id")
    ctx.conclude("supplier_vat_id", start, "VAT ID present, valid for its country and equal to the vendor master")


def _bank_details(ctx: AssessmentContext) -> None:
    s, m = ctx.supplier, ctx.master or {}
    assert s is not None
    start = len(ctx.findings)
    master_iban, registered = m.get("iban"), s.get("iban")
    master_ok = bool(master_iban) and iban_problem(master_iban) is None
    mev = Evidence(source="silver.supplier_master_records", reference=m.get("master_record_id"),
                   detail={"last_changed_date": str(m.get("last_changed_date")) if m else None,
                           "last_changed_by": m.get("last_changed_by")})
    if master_iban and not master_ok:
        ctx.add("SUPPLIER_MASTER_IBAN_INVALID", f"The vendor master IBAN fails validation: "
                f"{iban_problem(master_iban)}.", observed=mask_iban(master_iban), evidence=[mev],
                related=[m.get("master_record_id"), ctx.supplier_id], discriminator="master")
    if master_ok and registered and iban_problem(registered) is None and iban_key(master_iban) != iban_key(registered):
        ctx.add("SUPPLIER_BANK_DETAILS_CHANGED",
                "The vendor master IBAN differs from the IBAN registered at supplier onboarding "
                f"(last master change {m.get('last_changed_date')}). Unverified bank-data changes are a common "
                "payment-fraud pattern.", expected=mask_iban(registered), observed=mask_iban(master_iban),
                evidence=[mev, Evidence(source="silver.suppliers", reference=ctx.supplier_id)],
                related=[m.get("master_record_id"), ctx.supplier_id])
    iban = ctx.inv.supplier_iban.text()
    if not iban:
        ctx.add("INVOICE_IBAN_MISSING", "The invoice shows no IBAN; payment would use the vendor master IBAN.",
                field_name="supplier_iban")
    else:
        problem = iban_problem(iban)
        if problem:
            ctx.add("INVOICE_IBAN_INVALID", f"The IBAN on the invoice fails ISO 13616 validation: {problem}.",
                    expected="valid IBAN", observed=mask_iban(iban), field_name="supplier_iban")
        else:
            reference = master_iban if master_ok else (registered if registered and not iban_problem(registered)
                                                       else None)
            if reference and iban_key(iban) != iban_key(reference):
                ctx.add("INVOICE_IBAN_MISMATCH",
                        "The IBAN on the invoice differs from the verified bank account in the vendor master.",
                        expected=mask_iban(reference), observed=mask_iban(iban), field_name="supplier_iban",
                        evidence=[mev])
    bic = (ctx.inv.supplier_bic.text() or m.get("bic") or "").strip().upper()
    iban_for_bic = iban_key(master_iban if master_ok else registered)
    if bic and iban_for_bic and len(bic) in (8, 11) and bic[4:6] != iban_for_bic[:2]:
        ctx.add("SUPPLIER_BIC_INCONSISTENT", f"BIC country {bic[4:6]} differs from the IBAN country "
                f"{iban_for_bic[:2]}.", expected=iban_for_bic[:2], observed=bic[4:6], field_name="supplier_bic")
    ctx.conclude("supplier_bank_details", start, "IBAN valid and equal to the verified vendor master IBAN")
