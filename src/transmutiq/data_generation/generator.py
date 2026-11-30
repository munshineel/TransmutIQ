"""Initial (Stage 0) synthetic data generator for NordWerk GmbH.

NordWerk GmbH, its suppliers, employees and all records are FICTIONAL. Any
resemblance to real companies or people is coincidental.

Stage 0 scope: a small, reproducible dataset (10 suppliers, 22 invoices with
POs, goods receipts and basic process events) containing planted, labelled
errors. The full-scale generator (employees, emails, tickets, rework loops,
larger volumes) is Stage 1.

Usage::

    python -m transmutiq.data_generation.generator --seed 42
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from transmutiq.config.logging_config import configure_logging, get_logger
from transmutiq.config.settings import get_settings
from transmutiq.data_generation.models import (
    ErrorType,
    GoodsReceipt,
    GroundTruthLabel,
    Invoice,
    InvoiceFormat,
    ProcessEvent,
    PurchaseOrder,
    Supplier,
    SupplierCategory,
    SyntheticDataset,
    german_vat_check_digit,
)

logger = get_logger("transmutiq.data_generation.generator")

GENERATOR_VERSION = "0.1.0-stage0"
COMPANY_NAME = "NordWerk GmbH"
DATASET_NAME = "stage0"
BASE_DATE = date(2026, 1, 5)  # fixed anchor -> output does not depend on "today"
STANDARD_VAT_RATE = Decimal("0.19")
DELAYED_APPROVAL_THRESHOLD = timedelta(days=5)
N_BASE_INVOICES = 20
CENT = Decimal("0.01")

# name, legal form, street, postal code, city, category, payment terms
_SUPPLIER_SEED_DATA: list[tuple[str, str, str, str, str, SupplierCategory, int]] = [
    ("Brenner Stahlhandel", "GmbH", "Hafenstraße 12", "47051", "Duisburg", SupplierCategory.RAW_MATERIALS, 30),
    ("Kessler Präzisionsteile", "GmbH", "Industriestraße 4", "70173", "Stuttgart", SupplierCategory.COMPONENTS, 45),
    ("Ostwind Logistik", "GmbH & Co. KG", "Überseering 31", "28195", "Bremen", SupplierCategory.LOGISTICS, 14),
    ("Lindqvist Verpackungen", "GmbH", "Am Kanal 7", "30159", "Hannover", SupplierCategory.PACKAGING, 30),
    ("Thalberg Industriebedarf", "KG", "Werkstraße 88", "44135", "Dortmund", SupplierCategory.MRO, 30),
    ("Vogt & Söhne Elektrotechnik", "GmbH", "Lorenzer Platz 3", "90402", "Nürnberg", SupplierCategory.COMPONENTS, 60),
    ("Datenwerk Nord IT-Service", "GmbH", "Holstenbrücke 9", "24103", "Kiel", SupplierCategory.IT_SERVICES, 30),
    ("Grünfeld Energievertrieb", "GmbH", "Messeallee 21", "04109", "Leipzig", SupplierCategory.ENERGY, 14),
    ("Sauber & Co. Gebäudedienste", "GmbH", "Weserufer 15", "28217", "Bremen", SupplierCategory.FACILITY_SERVICES, 30),
    ("Hollmann Kunststofftechnik", "GmbH", "Niedermühlenkamp 2", "33602", "Bielefeld", SupplierCategory.COMPONENTS, 45),
]

# category -> (item description, unit price range in EUR, quantity range)
_ITEMS: dict[SupplierCategory, list[tuple[str, tuple[int, int], tuple[int, int]]]] = {
    SupplierCategory.RAW_MATERIALS: [("Stahlblech S235 2mm (t)", (850, 1150), (5, 40)), ("Aluminiumprofil 6060 (m)", (9, 16), (200, 1200))],
    SupplierCategory.COMPONENTS: [("Kugellager 6204-2RS", (4, 9), (200, 2000)), ("Steuerplatine Typ K7", (38, 75), (50, 400)), ("Spritzgussgehäuse PA6", (2, 6), (500, 5000))],
    SupplierCategory.LOGISTICS: [("LKW-Transport Bremen–München (Tour)", (900, 1600), (1, 12))],
    SupplierCategory.PACKAGING: [("Wellpappkarton 600x400x400", (1, 3), (1000, 8000)), ("Europalette neu", (14, 22), (50, 400))],
    SupplierCategory.MRO: [("Hydrauliköl HLP 46 (200 l Fass)", (380, 520), (2, 15)), ("Schutzhandschuhe EN388 (Paar)", (2, 5), (200, 1500))],
    SupplierCategory.IT_SERVICES: [("Wartung ERP-Schnittstelle (Std.)", (95, 140), (8, 80))],
    SupplierCategory.ENERGY: [("Erdgas Prozesswärme (MWh)", (45, 85), (50, 400))],
    SupplierCategory.FACILITY_SERVICES: [("Unterhaltsreinigung Werkhalle (Monat)", (2800, 4200), (1, 3))],
}

# (resource, role) – fictional NordWerk employees
_AP_CLERKS = [("J. Hoffmann", "AP Clerk"), ("M. Yilmaz", "AP Clerk")]
_APPROVERS = [("S. Richter", "Cost Center Manager"), ("T. Wagner", "Cost Center Manager"), ("K. Neumann", "Head of Production")]
_REQUESTERS = ["L. Schulz (Einkauf)", "P. Krüger (Produktion)", "A. Weber (Instandhaltung)"]
_COST_CENTERS = ["CC-1100 Produktion", "CC-1200 Instandhaltung", "CC-2100 Logistik", "CC-3100 Verwaltung"]
_WAREHOUSE = ["R. Becker (Wareneingang)", "D. Schmitt (Wareneingang)"]


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _make_vat_id(rng: random.Random) -> str:
    first = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(7))
    return f"DE{first}{german_vat_check_digit(first)}"


def _make_iban(rng: random.Random) -> str:
    blz = str(rng.randint(10000000, 89999999))
    account = f"{rng.randint(0, 9_999_999_999):010d}"
    bban = blz + account
    numeric = int("".join(str(int(c, 36)) for c in bban + "DE00"))
    return f"DE{98 - numeric % 97:02d}{bban}"


def _at(day: date, rng: random.Random, start_hour: int = 8, end_hour: int = 17) -> datetime:
    return datetime.combine(day, time(rng.randint(start_hour, end_hour - 1), rng.randint(0, 59)))


@dataclass
class _Plan:
    """Which base invoices receive which planted error (disjoint sets)."""

    incorrect_vat: list[int]
    missing_po: list[int]
    amount_mismatch: list[int]
    delayed_approval: list[int]
    duplicate_source: list[int]

    @classmethod
    def draw(cls, rng: random.Random, n: int) -> _Plan:
        picks = rng.sample(range(n), 10)
        return cls(picks[0:2], picks[2:4], picks[4:6], picks[6:8], picks[8:10])


class NordWerkGenerator:
    """Reproducible generator: same seed -> byte-identical output files."""

    def __init__(self, seed: int = 42, n_base_invoices: int = N_BASE_INVOICES) -> None:
        if n_base_invoices < 10:
            raise ValueError("need at least 10 base invoices to plant all error types")
        self.seed = seed
        self.n_base_invoices = n_base_invoices
        self.rng = random.Random(seed)

    # ------------------------------------------------------------------
    def generate(self) -> SyntheticDataset:
        rng = self.rng
        suppliers = self._suppliers()
        plan = _Plan.draw(rng, self.n_base_invoices)

        pos: list[PurchaseOrder] = []
        grs: list[GoodsReceipt] = []
        invoices: list[Invoice] = []
        labels: list[GroundTruthLabel] = []
        approval_delays: dict[str, timedelta] = {}

        def label(error: ErrorType, invoice_id: str, description: str, **kw: Any) -> None:
            labels.append(
                GroundTruthLabel(
                    label_id=f"GT-{len(labels) + 1:04d}",
                    error_type=error,
                    invoice_id=invoice_id,
                    description=description,
                    **kw,
                )
            )

        for i in range(self.n_base_invoices):
            supplier = suppliers[i % len(suppliers)]
            item, price_range, qty_range = rng.choice(_ITEMS[supplier.category])
            unit_price = _money(Decimal(rng.randint(price_range[0] * 100, price_range[1] * 100)) / 100)
            quantity = Decimal(rng.randint(*qty_range))
            po_number = f"PO-{450001 + i:06d}"
            invoice_id = f"INV-{100001 + i:06d}"
            order_date = BASE_DATE + timedelta(days=i * 3 + rng.randint(0, 2))
            receipt_date = order_date + timedelta(days=rng.randint(3, 10))
            invoice_date = receipt_date + timedelta(days=rng.randint(0, 3))
            received_date = invoice_date + timedelta(days=rng.randint(1, 4))
            invoice_format = rng.choices(list(InvoiceFormat), weights=[3, 2, 4, 2])[0]

            # --- PO and goods receipt (unless the PO is missing) ---
            po_net = _money(quantity * unit_price)
            gr_quantity = quantity
            inv_unit_price = unit_price
            inv_po_ref: str | None = po_number
            if i in plan.missing_po:
                variant = plan.missing_po.index(i)
                inv_po_ref = None if variant == 0 else f"PO-{990001 + i:06d}"
                label(
                    ErrorType.MISSING_PO,
                    invoice_id,
                    "Invoice has no PO reference"
                    if variant == 0
                    else "Invoice references a PO number that does not exist",
                    actual_value=inv_po_ref,
                )
            else:
                pos.append(
                    PurchaseOrder(
                        po_number=po_number,
                        supplier_id=supplier.supplier_id,
                        order_date=order_date,
                        requester=rng.choice(_REQUESTERS),
                        cost_center=rng.choice(_COST_CENTERS),
                        item_description=item,
                        quantity=quantity,
                        unit_price=unit_price,
                        net_amount=po_net,
                    )
                )
                if i in plan.amount_mismatch:
                    variant = plan.amount_mismatch.index(i)
                    if variant == 0:  # price variance: supplier bills a higher unit price
                        inv_unit_price = _money(unit_price * Decimal("1.08"))
                        label(
                            ErrorType.AMOUNT_MISMATCH,
                            invoice_id,
                            "Price variance: invoiced unit price 8% above PO price",
                            related_id=po_number,
                            expected_value=str(po_net),
                            actual_value=str(_money(quantity * inv_unit_price)),
                        )
                    else:  # quantity variance: only part delivered, full quantity billed
                        gr_quantity = quantity - max(Decimal(1), (quantity * Decimal("0.2")).to_integral_value())
                        label(
                            ErrorType.AMOUNT_MISMATCH,
                            invoice_id,
                            "Quantity variance: invoiced quantity exceeds goods received",
                            related_id=po_number,
                            expected_value=str(_money(gr_quantity * unit_price)),
                            actual_value=str(po_net),
                        )
                grs.append(
                    GoodsReceipt(
                        gr_number=f"GR-{500001 + i:06d}",
                        po_number=po_number,
                        receipt_date=receipt_date,
                        quantity_received=gr_quantity,
                        received_by=rng.choice(_WAREHOUSE),
                    )
                )

            # --- invoice amounts (possibly with planted VAT error) ---
            net = _money(quantity * inv_unit_price)
            vat_rate = STANDARD_VAT_RATE
            vat_amount = _money(net * vat_rate)
            if i in plan.incorrect_vat:
                variant = plan.incorrect_vat.index(i)
                correct_vat = vat_amount
                if variant == 0:  # outdated 16% rate applied
                    vat_rate = Decimal("0.16")
                    vat_amount = _money(net * vat_rate)
                    desc = "VAT charged at 16% instead of the standard 19%"
                else:  # rate printed correctly but amount miscalculated
                    vat_amount = _money(vat_amount + Decimal(rng.randint(500, 5000)) / 100)
                    desc = "VAT amount does not equal net amount x 19%"
                label(
                    ErrorType.INCORRECT_VAT,
                    invoice_id,
                    desc,
                    expected_value=str(correct_vat),
                    actual_value=str(vat_amount),
                )

            invoices.append(
                Invoice(
                    invoice_id=invoice_id,
                    invoice_number=f"{supplier.name[:3].upper()}-2026-{rng.randint(1000, 9999)}",
                    supplier_id=supplier.supplier_id,
                    po_number=inv_po_ref,
                    invoice_date=invoice_date,
                    due_date=invoice_date + timedelta(days=supplier.payment_terms_days),
                    received_date=received_date,
                    invoice_format=invoice_format,
                    item_description=item,
                    quantity=quantity,
                    unit_price=inv_unit_price,
                    net_amount=net,
                    vat_rate=vat_rate,
                    vat_amount=vat_amount,
                    gross_amount=net + vat_amount,
                    iban=supplier.iban,
                )
            )

            if i in plan.delayed_approval:
                delay = timedelta(days=rng.randint(12, 20), hours=rng.randint(0, 8))
                label(
                    ErrorType.DELAYED_APPROVAL,
                    invoice_id,
                    f"Approval waited {delay.days} days (threshold {DELAYED_APPROVAL_THRESHOLD.days} days)",
                    expected_value=f"<= {DELAYED_APPROVAL_THRESHOLD.days} days",
                    actual_value=f"{delay.total_seconds() / 3600:.1f} hours",
                )
            else:
                delay = timedelta(hours=rng.randint(4, 40))
            approval_delays[invoice_id] = delay

        # --- duplicates: re-submitted copies of clean invoices ---
        for variant, src_index in enumerate(plan.duplicate_source):
            original = invoices[src_index]
            dup_id = f"INV-{100001 + len(invoices):06d}"
            resend = original.received_date + timedelta(days=rng.randint(7, 14))
            if variant == 0:  # exact resend (e.g. payment reminder with invoice copy)
                number = original.invoice_number
                desc = "Exact duplicate: same supplier, invoice number and amount re-submitted"
                fmt = InvoiceFormat.PDF
            else:  # near-duplicate: invoice number formatted differently
                number = original.invoice_number.replace("-", "")
                desc = "Near-duplicate: same supplier, date and amount; invoice number formatted differently"
                fmt = InvoiceFormat.SCAN
            invoices.append(
                original.model_copy(
                    update={
                        "invoice_id": dup_id,
                        "invoice_number": number,
                        "received_date": resend,
                        "invoice_format": fmt,
                    }
                )
            )
            approval_delays[dup_id] = timedelta(hours=rng.randint(4, 40))
            label(ErrorType.DUPLICATE_INVOICE, dup_id, desc, related_id=original.invoice_id)

        events = self._process_events(invoices, approval_delays)
        dataset = SyntheticDataset(
            seed=self.seed,
            suppliers=suppliers,
            purchase_orders=pos,
            goods_receipts=grs,
            invoices=invoices,
            process_events=events,
            ground_truth=labels,
        )
        logger.info("Generated dataset (seed=%d): %s", self.seed, dataset.counts())
        return dataset

    # ------------------------------------------------------------------
    def _suppliers(self) -> list[Supplier]:
        return [
            Supplier(
                supplier_id=f"SUP-{1001 + n:04d}",
                name=f"{name} {legal_form}",
                legal_form=legal_form,
                street=street,
                postal_code=plz,
                city=city,
                vat_id=_make_vat_id(self.rng),
                iban=_make_iban(self.rng),
                category=category,
                payment_terms_days=terms,
            )
            for n, (name, legal_form, street, plz, city, category, terms) in enumerate(_SUPPLIER_SEED_DATA)
        ]

    def _process_events(
        self, invoices: list[Invoice], approval_delays: dict[str, timedelta]
    ) -> list[ProcessEvent]:
        rng = self.rng
        events: list[ProcessEvent] = []

        def add(case: str, activity: str, ts: datetime, who: tuple[str, str], system: str) -> None:
            events.append(
                ProcessEvent(
                    event_id=f"EV-{len(events) + 1:06d}",
                    case_id=case,
                    activity=activity,
                    timestamp=ts,
                    resource=who[0],
                    resource_role=who[1],
                    source_system=system,
                )
            )

        system = ("SYSTEM", "Automated")
        for inv in invoices:
            clerk = rng.choice(_AP_CLERKS)
            ts = _at(inv.received_date, rng)
            channel = "Peppol/E-Mail" if inv.invoice_format is InvoiceFormat.XRECHNUNG else "E-Mail/Post"
            add(inv.invoice_id, "Invoice Received", ts, system, channel)
            ts += timedelta(hours=rng.randint(1, 30))
            if inv.invoice_format is InvoiceFormat.XRECHNUNG:
                add(inv.invoice_id, "Import E-Invoice", ts, system, "ERP")
            else:
                if inv.invoice_format is InvoiceFormat.SCAN:
                    add(inv.invoice_id, "Scan Document", ts, clerk, "Scanner")
                    ts += timedelta(minutes=rng.randint(10, 240))
                add(inv.invoice_id, "Manual Data Entry", ts, clerk, "ERP")
            if inv.po_number is not None:
                ts += timedelta(hours=rng.randint(1, 24))
                add(inv.invoice_id, "Match Purchase Order", ts, clerk, "ERP")
            ts += timedelta(hours=rng.randint(1, 12))
            add(inv.invoice_id, "Request Approval", ts, clerk, "ERP Workflow")
            ts += approval_delays[inv.invoice_id]
            add(inv.invoice_id, "Approve Invoice", ts, rng.choice(_APPROVERS), "ERP Workflow")
            ts += timedelta(hours=rng.randint(2, 48))
            add(inv.invoice_id, "Schedule Payment (simulated)", ts, clerk, "ERP")
        return events


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
OPERATIONAL_FILES: dict[str, type[BaseModel]] = {
    "suppliers": Supplier,
    "purchase_orders": PurchaseOrder,
    "goods_receipts": GoodsReceipt,
    "invoices": Invoice,
    "process_events": ProcessEvent,
}
GROUND_TRUTH_FILE = "ground_truth_labels"


def _write_csv(path: Path, model: type[BaseModel], rows: list[BaseModel]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(model.model_fields)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            data = row.model_dump(mode="json")
            writer.writerow({k: "" if data[k] is None else data[k] for k in fields})
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_dataset(dataset: SyntheticDataset, raw_dir: Path, ground_truth_dir: Path) -> dict[str, Any]:
    """Write operational CSVs to ``raw_dir`` and labels to ``ground_truth_dir`` (separately)."""
    hashes: dict[str, str] = {}
    for name, model in OPERATIONAL_FILES.items():
        hashes[f"{name}.csv"] = _write_csv(raw_dir / f"{name}.csv", model, getattr(dataset, name))
    gt_hash = _write_csv(ground_truth_dir / f"{GROUND_TRUTH_FILE}.csv", GroundTruthLabel, dataset.ground_truth)

    manifest = {
        "dataset": DATASET_NAME,
        "company": COMPANY_NAME,
        "synthetic": True,
        "disclaimer": "Fictional company and fully synthetic data. Not real business records.",
        "generator_version": GENERATOR_VERSION,
        "seed": dataset.seed,
        "counts": dataset.counts(),
        "files_sha256": hashes,
    }
    (raw_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    gt_manifest = {
        "dataset": DATASET_NAME,
        "note": "Ground-truth labels for planted errors. Never join into operational inputs of detectors.",
        "seed": dataset.seed,
        "labels_by_type": {
            e.value: sum(1 for lbl in dataset.ground_truth if lbl.error_type is e) for e in ErrorType
        },
        "files_sha256": {f"{GROUND_TRUTH_FILE}.csv": gt_hash},
    }
    (ground_truth_dir / "manifest.json").write_text(
        json.dumps(gt_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def _read_csv(path: Path, model: type[BaseModel]) -> list[Any]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [
            model.model_validate({k: (None if v == "" else v) for k, v in row.items()})
            for row in csv.DictReader(handle)
        ]


def load_dataset(raw_dir: Path, ground_truth_dir: Path) -> SyntheticDataset:
    """Load and re-validate a dataset written by :func:`write_dataset`."""
    manifest = json.loads((raw_dir / "manifest.json").read_text(encoding="utf-8"))
    parts = {name: _read_csv(raw_dir / f"{name}.csv", model) for name, model in OPERATIONAL_FILES.items()}
    labels = _read_csv(ground_truth_dir / f"{GROUND_TRUTH_FILE}.csv", GroundTruthLabel)
    return SyntheticDataset(seed=manifest["seed"], ground_truth=labels, **parts)


def default_dirs() -> tuple[Path, Path]:
    settings = get_settings()
    return settings.raw_dir / DATASET_NAME, settings.ground_truth_dir / DATASET_NAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the Stage 0 NordWerk GmbH synthetic dataset.")
    parser.add_argument("--seed", type=int, default=None, help="random seed (default: RANDOM_SEED or 42)")
    parser.add_argument("--raw-dir", type=Path, default=None)
    parser.add_argument("--ground-truth-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)
    seed = settings.random_seed if args.seed is None else args.seed
    raw_default, gt_default = default_dirs()
    raw_dir = args.raw_dir or raw_default
    gt_dir = args.ground_truth_dir or gt_default

    from transmutiq.data_generation.validation import check_ground_truth, check_integrity

    dataset = NordWerkGenerator(seed=seed).generate()
    problems = check_integrity(dataset) + check_ground_truth(dataset)
    if problems:
        for problem in problems:
            logger.error("Validation problem: %s", problem)
        return 1
    manifest = write_dataset(dataset, raw_dir, gt_dir)
    print(f"Synthetic data for {COMPANY_NAME} (FICTIONAL) written with seed {seed}:")
    for name, count in manifest["counts"].items():
        print(f"  {name:<22} {count:>4}")
    print(f"Operational records: {raw_dir}")
    print(f"Ground truth labels: {gt_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
