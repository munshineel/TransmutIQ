"""Deterministic financial and business validation of an extracted invoice (Decimal only).

Validation *explains*; it never corrects. Every check returns findings with the stated value,
the computed value and the tolerance used, and sets the field's validation status. Failed
checks mark the field ``invalid`` (a conflicting field stays ``conflicting``); values are never
changed. Tolerances are configurable (DocumentIntelligenceConfig) and documented in
docs/methodology/INVOICE_EXTRACTION_METHODOLOGY.md.

VAT rates are checked against the supplier country's configured rate list; an unusual rate is
a *warning*, never an error, because rates change and exemptions exist. German rates are not
assumed for foreign suppliers.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from transmutiq.data_generation.models import german_vat_check_digit, iban_is_valid
from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.models import (
    ExtractedInvoiceDocument,
    FieldStatus,
    FieldValue,
    Severity,
    ValidationFinding,
    ValidationStatus,
)

CENT = Decimal("0.01")

#: ISO 13616 IBAN lengths (SEPA and neighbouring countries).
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "CH": 21, "CY": 28, "CZ": 24,
    "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GI": 23, "GL": 18, "GR": 27,
    "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27,
    "ME": 22, "MK": 19, "MT": 31, "NL": 18, "NO": 15, "PL": 28, "PT": 25, "RO": 24, "RS": 22, "SA": 24, "SE": 24,
    "SI": 19, "SK": 24, "SM": 27, "TR": 26, "UA": 29, "VA": 22, "XK": 20,
}

#: VAT identification number formats (structure only; German IDs also get the ISO 7064 check digit).
VAT_ID_FORMATS: dict[str, str] = {
    "AT": r"ATU\d{8}", "BE": r"BE[01]\d{9}", "BG": r"BG\d{9,10}", "CY": r"CY\d{8}[A-Z]", "CZ": r"CZ\d{8,10}",
    "DE": r"DE\d{9}", "DK": r"DK\d{8}", "EE": r"EE\d{9}", "EL": r"EL\d{9}", "ES": r"ES[A-Z0-9]\d{7}[A-Z0-9]",
    "FI": r"FI\d{8}", "FR": r"FR[0-9A-Z]{2}\d{9}", "HR": r"HR\d{11}", "HU": r"HU\d{8}", "IE": r"IE\d{7}[A-Z]{1,2}|IE\d[A-Z+*]\d{5}[A-Z]",
    "IT": r"IT\d{11}", "LT": r"LT(\d{9}|\d{12})", "LU": r"LU\d{8}", "LV": r"LV\d{11}", "MT": r"MT\d{8}",
    "NL": r"NL\d{9}B\d{2}", "PL": r"PL\d{10}", "PT": r"PT\d{9}", "RO": r"RO\d{2,10}", "SE": r"SE\d{12}",
    "SI": r"SI\d{8}", "SK": r"SK\d{10}", "GB": r"GB(\d{9}|\d{12}|GD\d{3}|HA\d{3})", "XI": r"XI\d{9}",
    "CH": r"CHE-?\d{3}\.?\d{3}\.?\d{3}( ?(MWST|TVA|IVA))?", "NO": r"NO\d{9}(MVA)?",
}

#: VAT rates in percent by country (standard, reduced, zero). Configured list, reviewed 2026-11;
#: used for plausibility *warnings* only. Recently changed standard rates keep the previous value.
VAT_RATES: dict[str, set[Decimal]] = {k: {Decimal(x) for x in v} for k, v in {
    "DE": ["19", "7", "0"], "AT": ["20", "13", "10", "0"], "BE": ["21", "12", "6", "0"], "BG": ["20", "9", "0"],
    "HR": ["25", "13", "5", "0"], "CY": ["19", "9", "5", "3", "0"], "CZ": ["21", "12", "0"], "DK": ["25", "0"],
    "EE": ["24", "22", "13", "9", "5", "0"], "FI": ["25.5", "24", "14", "13.5", "10", "0"],
    "FR": ["20", "10", "5.5", "2.1", "0"], "GR": ["24", "13", "6", "0"], "HU": ["27", "18", "5", "0"],
    "IE": ["23", "13.5", "9", "4.8", "0"], "IT": ["22", "10", "5", "4", "0"], "LV": ["21", "12", "5", "0"],
    "LT": ["21", "12", "9", "5", "0"], "LU": ["17", "16", "14", "8", "3", "0"], "MT": ["18", "7", "5", "0"],
    "NL": ["21", "9", "0"], "PL": ["23", "8", "5", "0"], "PT": ["23", "13", "6", "0"],
    "RO": ["21", "19", "11", "9", "5", "0"], "SK": ["23", "20", "19", "5", "0"], "SI": ["22", "9.5", "5", "0"],
    "ES": ["21", "10", "4", "0"], "SE": ["25", "12", "6", "0"], "GB": ["20", "5", "0"],
    "CH": ["8.1", "3.8", "2.6", "7.7", "3.7", "2.5", "0"], "NO": ["25", "15", "12", "0"],
}.items()}
#: German temporary rates (COVID-19 relief), valid for supplies from 2020-07-01 to 2020-12-31.
DE_TEMPORARY_RATES = ({Decimal("16"), Decimal("5")}, date(2020, 7, 1), date(2020, 12, 31))

#: Active ISO 4217 codes accepted without a warning (others that look like a code get a warning).
ISO_4217: frozenset[str] = frozenset(
    "EUR GBP CHF USD PLN CZK DKK SEK NOK HUF RON BGN ISK TRY RSD BAM MKD ALL MDL UAH GEL JPY CNY HKD SGD KRW INR "
    "AUD NZD CAD MXN BRL ZAR AED SAR ILS TWD THB MYR IDR PHP VND EGP MAD TND NGN KES CLP COP PEN ARS QAR KWD".split())

REQUIRED_FIELDS = ("invoice.invoice_number", "invoice.invoice_date", "supplier.name", "invoice.currency",
                   "invoice.net_amount", "invoice.vat_amount", "invoice.gross_amount")
RECOMMENDED_FIELDS = {"supplier.vat_id": Severity.WARNING, "customer.name": Severity.WARNING,
                      "supplier.address": Severity.INFO, "invoice.due_date": Severity.INFO,
                      "supplier.iban": Severity.INFO, "invoice.purchase_order_reference": Severity.INFO}


def _q(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class _Validator:
    def __init__(self, doc: ExtractedInvoiceDocument, config: DocumentIntelligenceConfig, today: date) -> None:
        self.doc, self.cfg, self.today = doc, config, today
        self.findings: list[ValidationFinding] = []

    # --- helpers ---
    def add(self, code: str, severity: Severity, fld: str | None, message: str, *, stated: object = None,
            computed: object = None, tolerance: object = None) -> None:
        self.findings.append(ValidationFinding(
            code=code, severity=severity, field=fld, message=message,
            stated_value=None if stated is None else str(stated),
            computed_value=None if computed is None else str(computed),
            tolerance=None if tolerance is None else str(tolerance)))
        if fld and "." in fld and not fld.startswith(("line_items", "tax_breakdown", "metadata")):
            try:
                fv = self.doc.field(fld)
            except AttributeError:
                return
            self.mark(fv, ValidationStatus.INVALID if severity is Severity.ERROR else ValidationStatus.WARNING)

    @staticmethod
    def mark(fv: FieldValue, status: ValidationStatus) -> None:
        order = [ValidationStatus.NOT_CHECKED, ValidationStatus.VALID, ValidationStatus.WARNING, ValidationStatus.INVALID]
        if order.index(status) > order.index(fv.validation_status):
            fv.validation_status = status
        if status is ValidationStatus.INVALID and fv.status not in (FieldStatus.CONFLICTING, FieldStatus.MISSING):
            fv.status = FieldStatus.INVALID

    def ok(self, *fields: str) -> None:
        for name in fields:
            fv = self.doc.field(name)
            if fv.is_present:
                self.mark(fv, ValidationStatus.VALID)

    def dec(self, name: str) -> Decimal | None:
        fv = self.doc.field(name)
        if not fv.is_present or fv.status is FieldStatus.INVALID and fv.value is None:
            return None
        return fv.as_decimal()

    # --- checks ---
    def required(self) -> None:
        for name in REQUIRED_FIELDS:
            if not self.doc.field(name).is_present:
                self.add("required_field_missing", Severity.ERROR, name, f"required field {name} was not found")
        for name, severity in RECOMMENDED_FIELDS.items():
            if not self.doc.field(name).is_present:
                self.add("recommended_field_missing", severity, name, f"field {name} was not found")

    def dates(self) -> None:
        inv = self.doc.invoice
        issue, due = inv.invoice_date.as_date(), inv.due_date.as_date()
        if issue:
            if issue > self.today + timedelta(days=self.cfg.future_date_tolerance_days):
                self.add("invoice_date_in_future", Severity.ERROR, "invoice.invoice_date",
                         f"invoice date lies after the reference date {self.today.isoformat()}", stated=issue)
            elif issue < self.today - timedelta(days=self.cfg.max_invoice_age_days):
                self.add("invoice_date_old", Severity.WARNING, "invoice.invoice_date",
                         f"invoice date is more than {self.cfg.max_invoice_age_days} days before the reference date",
                         stated=issue)
            else:
                self.ok("invoice.invoice_date")
        if due:
            if issue and due < issue:
                self.add("due_date_before_invoice_date", Severity.ERROR, "invoice.due_date",
                         "due date lies before the invoice date", stated=due, computed=issue)
            elif issue and (due - issue).days > self.cfg.max_payment_term_days:
                self.add("payment_term_unusually_long", Severity.WARNING, "invoice.due_date",
                         f"payment term of {(due - issue).days} days exceeds {self.cfg.max_payment_term_days} days",
                         stated=due)
            else:
                self.ok("invoice.due_date")

    def currency(self) -> None:
        fv = self.doc.invoice.currency
        if not fv.is_present:
            return
        code = fv.value or ""
        if not re.fullmatch(r"[A-Z]{3}", code):
            self.add("currency_code_invalid", Severity.ERROR, "invoice.currency",
                     "currency is not a three-letter ISO 4217 code", stated=code)
        elif code not in ISO_4217:
            self.add("currency_code_unrecognised", Severity.WARNING, "invoice.currency",
                     "currency code is not in the configured ISO 4217 list", stated=code)
        else:
            self.ok("invoice.currency")

    def vat_ids(self) -> None:
        for name in ("supplier.vat_id", "customer.vat_id"):
            fv = self.doc.field(name)
            if not fv.is_present:
                continue
            raw = (fv.value or "").replace(" ", "").upper()
            prefix = raw[:2]
            pattern = VAT_ID_FORMATS.get("CH" if raw.startswith("CHE") else prefix)
            if pattern is None:
                self.add("vat_id_country_unknown", Severity.WARNING, name,
                         f"no format rule configured for VAT ID prefix {prefix!r}", stated=fv.value)
                continue
            if not re.fullmatch(pattern, raw):
                self.add("vat_id_format_invalid", Severity.ERROR, name,
                         f"VAT ID does not match the {prefix} format", stated=fv.value)
                continue
            if prefix == "DE" and german_vat_check_digit(raw[2:10]) != int(raw[10]):
                self.add("vat_id_checksum_invalid", Severity.ERROR, name,
                         "German VAT ID fails the ISO 7064 MOD 11,10 check digit", stated=fv.value,
                         computed=f"check digit {german_vat_check_digit(raw[2:10])}")
                continue
            self.ok(name)
        sup, cus = self.doc.supplier.vat_id.value, self.doc.customer.vat_id.value
        if sup and cus and sup.replace(" ", "") == cus.replace(" ", ""):
            self.add("supplier_customer_vat_id_identical", Severity.WARNING, "supplier.vat_id",
                     "supplier and customer VAT IDs are identical", stated=sup)

    def iban(self) -> None:
        fv = self.doc.supplier.iban
        if not fv.is_present:
            return
        iban = (fv.value or "").replace(" ", "").upper()
        country = iban[:2]
        if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{8,30}", iban):
            self.add("iban_format_invalid", Severity.ERROR, "supplier.iban", "IBAN structure is invalid", stated=fv.value)
            return
        expected = IBAN_LENGTHS.get(country)
        if expected is None:
            self.add("iban_country_unknown", Severity.WARNING, "supplier.iban",
                     f"no IBAN length configured for country {country}", stated=fv.value)
        elif len(iban) != expected:
            self.add("iban_length_invalid", Severity.ERROR, "supplier.iban",
                     f"{country} IBANs have {expected} characters", stated=len(iban), computed=expected)
            return
        if not iban_is_valid(iban):
            self.add("iban_checksum_invalid", Severity.ERROR, "supplier.iban",
                     "IBAN fails the ISO 13616 MOD-97 checksum", stated=fv.value)
            return
        self.ok("supplier.iban")

    def totals(self) -> None:
        tol = self.cfg.amount_tolerance
        net, vat, gross = self.dec("invoice.net_amount"), self.dec("invoice.vat_amount"), self.dec("invoice.gross_amount")
        payable = self.dec("invoice.payable_amount")
        for name, value in (("invoice.net_amount", net), ("invoice.vat_amount", vat), ("invoice.gross_amount", gross)):
            if value is not None and value.as_tuple().exponent < -2:  # type: ignore[operator]
                self.add("amount_precision", Severity.WARNING, name, "amount has more than two decimals", stated=value)
        if net is not None and vat is not None and gross is not None:
            diff = net + vat - gross
            if abs(diff) > tol:
                self.add("totals_mismatch", Severity.ERROR, "invoice.gross_amount",
                         "net amount + VAT amount does not equal the gross amount", stated=gross,
                         computed=net + vat, tolerance=tol)
            else:
                self.ok("invoice.net_amount", "invoice.vat_amount", "invoice.gross_amount")
        if gross is not None and payable is not None and abs(gross - payable) > tol:
            self.add("payable_differs_from_gross", Severity.INFO, "invoice.payable_amount",
                     "amount due differs from the gross amount (prepayment or rounding)", stated=payable, computed=gross)
        is_credit = (self.doc.invoice.invoice_type_code.value or "") in ("381", "396")
        if gross is not None and gross < 0 and not is_credit:
            self.add("negative_total", Severity.WARNING, "invoice.gross_amount",
                     "negative gross amount on a document that is not a credit note", stated=gross)

    def lines(self) -> None:
        doc, tol = self.doc, self.cfg.line_tolerance
        for idx, line in enumerate(doc.line_items, start=1):
            if line.quantity is not None and line.unit_price is not None and line.net_amount is not None:
                computed = _q(line.quantity * line.unit_price)
                if abs(computed - line.net_amount) > tol:
                    self.add("line_amount_mismatch", Severity.ERROR, f"line_items[{idx}]",
                             f"line {line.position or idx}: quantity x unit price does not equal the line net amount",
                             stated=line.net_amount, computed=computed, tolerance=tol)
        nets = [ln.net_amount for ln in doc.line_items if ln.net_amount is not None]
        if not nets:
            return
        line_sum = sum(nets, Decimal("0"))
        line_total = self.dec("invoice.line_total_amount")
        net = self.dec("invoice.net_amount")
        structured = doc.metadata.extraction_method.value in ("xml", "embedded_xml")
        if line_total is not None:
            if abs(line_sum - line_total) > self.cfg.amount_tolerance:
                self.add("line_sum_mismatch", Severity.ERROR, "invoice.line_total_amount",
                         "sum of line net amounts does not equal the stated line total", stated=line_total,
                         computed=line_sum, tolerance=self.cfg.amount_tolerance)
            if net is not None and abs(line_total - net) > self.cfg.amount_tolerance:
                self.add("line_total_differs_from_net", Severity.WARNING, "invoice.net_amount",
                         "line total differs from the tax-exclusive amount (document-level allowances/charges are "
                         "not evaluated)", stated=net, computed=line_total)
        elif net is not None and abs(line_sum - net) > self.cfg.amount_tolerance:
            self.add("line_sum_mismatch", Severity.ERROR if structured else Severity.WARNING, "invoice.net_amount",
                     "sum of line net amounts does not equal the net amount"
                     + ("" if structured else " (may also mean that not every line was read from the text)"),
                     stated=net, computed=line_sum, tolerance=self.cfg.amount_tolerance)

    def tax(self) -> None:
        doc, tol = self.doc, self.cfg.tax_tolerance_per_rate
        vat, net = self.dec("invoice.vat_amount"), self.dec("invoice.net_amount")
        rows = doc.tax_breakdown
        if rows:
            for idx, row in enumerate(rows, start=1):
                if row.rate is not None and row.taxable_amount is not None and row.tax_amount is not None:
                    computed = _q(row.taxable_amount * row.rate / Decimal(100))
                    if abs(computed - row.tax_amount) > tol:
                        self.add("vat_breakdown_amount_mismatch", Severity.ERROR, f"tax_breakdown[{idx}]",
                                 f"VAT {row.rate} %: taxable amount x rate does not equal the stated VAT amount",
                                 stated=row.tax_amount, computed=computed, tolerance=tol)
            taxes = [r.tax_amount for r in rows if r.tax_amount is not None]
            if vat is not None and taxes and abs(sum(taxes, Decimal(0)) - vat) > self.cfg.amount_tolerance:
                self.add("vat_breakdown_total_mismatch", Severity.ERROR, "invoice.vat_amount",
                         "sum of the VAT breakdown does not equal the VAT total", stated=vat,
                         computed=sum(taxes, Decimal(0)), tolerance=self.cfg.amount_tolerance)
            bases = [r.taxable_amount for r in rows if r.taxable_amount is not None]
            if net is not None and bases and len(bases) == len(rows) and \
                    abs(sum(bases, Decimal(0)) - net) > self.cfg.amount_tolerance:
                self.add("vat_breakdown_base_mismatch", Severity.ERROR, "invoice.net_amount",
                         "sum of the taxable amounts in the VAT breakdown does not equal the net amount", stated=net,
                         computed=sum(bases, Decimal(0)), tolerance=self.cfg.amount_tolerance)
            # line nets per rate vs breakdown base (structured documents)
            per_rate: dict[Decimal, Decimal] = defaultdict(Decimal)
            for line in doc.line_items:
                if line.vat_rate is not None and line.net_amount is not None:
                    per_rate[line.vat_rate.normalize()] += line.net_amount
            if per_rate and all(r.rate is not None and r.taxable_amount is not None for r in rows):
                for row in rows:
                    key = row.rate.normalize()  # type: ignore[union-attr]
                    if key in per_rate and abs(per_rate[key] - row.taxable_amount) > self.cfg.amount_tolerance:  # type: ignore[operator]
                        self.add("vat_breakdown_lines_mismatch", Severity.WARNING, "tax_breakdown",
                                 f"line net amounts at {row.rate} % do not add up to the breakdown taxable amount "
                                 "(allowances/charges are not evaluated)", stated=row.taxable_amount,
                                 computed=per_rate[key])
        else:
            rate = self.dec("invoice.vat_rate")
            if rate is not None and net is not None and vat is not None:
                computed = _q(net * rate / Decimal(100))
                if abs(computed - vat) > tol:
                    self.add("vat_amount_mismatch", Severity.ERROR, "invoice.vat_amount",
                             f"net amount x {rate} % does not equal the VAT amount", stated=vat, computed=computed,
                             tolerance=tol)
        self._rate_plausibility()

    def _rate_plausibility(self) -> None:
        doc = self.doc
        country = (doc.supplier.country.value or "").upper() or \
            ((doc.supplier.vat_id.value or "")[:2].upper().replace("EL", "GR") or None)
        rates = {r.rate.normalize() for r in doc.tax_breakdown if r.rate is not None}
        header_rate = self.dec("invoice.vat_rate")
        if header_rate is not None:
            rates.add(header_rate.normalize())
        rates |= {ln.vat_rate.normalize() for ln in doc.line_items if ln.vat_rate is not None}
        if not rates or not country:
            return
        allowed = VAT_RATES.get(country)
        if allowed is None:
            self.add("vat_rate_country_unknown", Severity.INFO, "invoice.vat_rate",
                     f"no VAT rate list configured for supplier country {country}")
            return
        issue = doc.invoice.invoice_date.as_date()
        for rate in sorted(rates):
            if rate in {a.normalize() for a in allowed}:
                if rate == 0:
                    if country == "DE":
                        self.add("zero_rate_domestic", Severity.WARNING, "invoice.vat_rate",
                                 "0 % VAT from a German supplier requires an exemption reason (e.g. section 4 UStG)",
                                 stated=rate)
                    else:
                        self.add("zero_rate_cross_border", Severity.INFO, "invoice.vat_rate",
                                 f"0 % VAT from a {country} supplier: reverse charge or intra-community supply expected; "
                                 "the exemption note is not verified", stated=rate)
                continue
            temp, start, end = DE_TEMPORARY_RATES
            if country == "DE" and rate in temp and issue and start <= issue <= end:
                continue
            self.add("vat_rate_unusual_for_country", Severity.WARNING, "invoice.vat_rate",
                     f"{rate} % is not a configured VAT rate for {country} "
                     f"({', '.join(str(a) for a in sorted(allowed, reverse=True))})", stated=rate)


def validate_document(doc: ExtractedInvoiceDocument, config: DocumentIntelligenceConfig,
                      reference_date: date | None = None) -> list[ValidationFinding]:
    """Run all deterministic checks; appends findings to ``doc`` and returns the new ones."""
    today = reference_date or (date.fromisoformat(config.reference_date) if config.reference_date else date.today())
    v = _Validator(doc, config, today)
    v.required()
    v.dates()
    v.currency()
    v.vat_ids()
    v.iban()
    v.totals()
    v.lines()
    v.tax()
    # names, addresses, invoice number and PO reference have no deterministic check: they stay "not_checked"
    doc.validation_findings.extend(v.findings)
    return v.findings
