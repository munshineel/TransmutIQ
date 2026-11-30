# Synthetic Data Methodology — Stage 1

> **Disclosure.** NordWerk GmbH is a **fictional** German manufacturing company.
> Every supplier, employee, invoice, e-mail and bank in this dataset is
> **synthetic**, produced by code in `src/transmutiq/data_generation/stage1/`.
> All e-mail domains end in `.example`, all banks are invented, and IBANs and
> VAT IDs are randomly generated numbers that only pass the checksum. Any
> resemblance to a real company or person is coincidental.

This document explains how the Stage 1 accounts payable (AP) dataset is
generated, how errors are planted and labelled, how ground truth is kept apart
from operational data, and how quality and reproducibility are verified. The
table and field reference is in
[`docs/architecture/STAGE_1_DATA_MODEL.md`](../architecture/STAGE_1_DATA_MODEL.md);
the Stage 0 prototype is described in [`SYNTHETIC_DATA_STAGE0.md`](SYNTHETIC_DATA_STAGE0.md).

## 1. Purpose

Later stages discover the AP process (Stage 3), score automation opportunities
(Stage 4), extract invoice fields (Stage 5), detect exceptions (Stage 6),
answer status questions (Stage 7) and measure before/after impact (Stage 8).
All of them need one realistic, internally consistent AP history in which:

* the "right answer" is known for every planted problem, so detection can be
  measured with precision and recall rather than judged by eye;
* the event log comes from a simulated AP team with real waiting times,
  rework and bottlenecks, so process mining finds something worth finding;
* nothing in the operational files gives the answer away.

## 2. How to generate

```bash
python scripts/generate_synthetic_data.py                 # defaults, seed 42 → data/
python scripts/generate_synthetic_data.py --profile small --output-dir /tmp/nw
python scripts/generate_synthetic_data.py --seed 7 --suppliers 150 --invoices 1000 \
       --purchase-orders 400 --goods-receipts 450 --formats csv
python scripts/generate_synthetic_data.py --help          # every option
```

Options: `--seed`, `--profile {default,small}`, `--suppliers`, `--employees`,
`--purchase-orders`, `--goods-receipts`, `--invoices`, `--emails`,
`--support-tickets`, `--start-date`, `--end-date`, `--sample-documents`,
`--formats csv,parquet`, `--output-dir`, `--no-quality-gate`. Exit code 0 =
written and quality report PASS, 1 = quality gate failed, 2 = invalid arguments
(nothing is written). Sizes are never hard-coded in the generator; they come
from `GenerationConfig` (`stage1/config.py`), which validates them (for example,
there must be at least one goods receipt per goods purchase order, and enough
invoices to plant every category).

### Default configuration (seed 42)

| Setting | Value |
|---|---|
| Data period | 2025-01-01 to 2026-06-30 (18 months, every calendar month present) |
| Snapshot date ("today" in the synthetic world) | 2026-06-30 |
| Suppliers / employees | 120 / 30 |
| Purchase orders / goods receipts / invoices | 320 / 360 / 720 |
| E-mails / support tickets | 420 requested (675 written, see §6) / 160 |
| Share of goods POs | 60 % (the rest are service POs) |
| Domestic supplier share | 80 % |
| Approval SLA | 5 days |
| Price tolerance for PO matching | 2 % |
| Minimum planted records per error category | 3 |

## 3. Generation pipeline

`Stage1Generator` (`stage1/generator.py`) runs these steps in a fixed order.
Each domain draws from its own random stream,
`random.Random("transmutiq-stage1:{seed}:{domain}")`, and the process simulation
uses one stream per invoice, so changing one part (say, the number of e-mails)
does not shift the random numbers of every other table.

1. **Organisation.** Company profile, 5 departments (Accounts Payable,
   Procurement, Receiving and Warehouse, Finance Management, Operations) and
   30 employees with roles (AP clerks, AP team lead, buyers, warehouse clerks,
   cost-centre managers, controllers, head of finance, CFO, ...) and approval
   limits.
2. **Suppliers.** 120 suppliers in 10 categories (raw materials, components,
   MRO, packaging, office supplies, catering, logistics, IT services, energy,
   facility services). 80 % German, the rest from AT, NL, PL, CZ, IT, FR, DK
   and GB. Each has a checksum-valid VAT ID and IBAN, a BIC, a fictional bank,
   payment terms (some with early-payment discount), a risk class and a
   preferred invoice format. The supplier onboarding record is strict; the
   vendor master record (`supplier_master_records`) is a separate copy that can
   drift or have gaps, as in a real ERP.
3. **Purchasing and invoicing.** For each PO the date of the first delivery or
   service invoice is drawn with seasonal month weights (slower in August and
   late December), and the PO date is derived backwards. Goods POs get one or
   more deliveries (partial deliveries, short deliveries and rejected units
   occur naturally); each delivery gets a goods receipt, sometimes posted a few
   days after physical receipt. Service POs are invoiced monthly or per
   milestone. A share of invoices has no PO by design (utilities, catering,
   small office purchases). Supplier prices may move slightly within the price
   tolerance.
4. **Duplicates** are added as extra invoices (see §4).
5. **Invoice IDs** are assigned in received-date order.
6. **Planting.** Errors are injected into the mutable specs (§4).
7. **Process simulation.** Every invoice runs through the simulated as-is AP
   team (§5), producing process events, approvals, holds, supplier contacts
   and payments.
8. **Communication pass.** E-mails and support tickets are written from what
   actually happened in the simulation, plus routine traffic (§6).
9. **Assembly.** Specs are converted into validated Pydantic records; outcome
   labels (overdue, rework) are derived; interacting labels are linked.

### German conventions

* VAT: 19 % standard; 7 % for catering; 0 % for EU suppliers (reverse charge,
  §13b UStG) and for non-EU suppliers.
* VAT IDs follow each country's format; German VAT IDs carry the official
  check digit (ISO 7064 MOD 11,10). IBANs follow ISO 13616 with a valid mod-97
  checksum; BICs are 8 or 11 characters.
* Structured data uses ISO 8601 dates and dot decimals. Documents, e-mails and
  sample invoices use German formats (`31.03.2026`, `1.234,56 €`) when the
  language is German.
* Money is `Decimal` everywhere, rounded half-up to the cent. Foreign-currency
  invoices (GBP, CHF) carry a fixed fictional FX rate (GBP 1.17, CHF 1.06) used
  for EUR thresholds.
* Payment runs happen on Tuesdays and Fridays.

## 4. Planted errors and ground truth

There are 16 error categories (`ErrorCategory` in `stage1/models.py`). For
each category, the number of records to plant is
`max(min_planted_per_category, round(rate × base))`, where the base is the
number of invoices (or suppliers or payments, as noted). Rates are configurable
via `GenerationConfig.error_rates`.

| Category | Default rate | Injection methods | Detection rule (what a detector should check) |
|---|---|---|---|
| duplicate_invoice | 2.0 % | exact copy, new number, reformatted number, reissued with new date | earlier invoice of the same supplier with equal normalised invoice number, or equal gross amount and invoice date |
| incorrect_vat_rate | 1.5 % | outdated 16 %, reduced rate on standard goods, foreign VAT instead of reverse charge | VAT rate differs from the expected rate |
| incorrect_vat_amount | 1.5 % | arithmetic offset, transposed digits, VAT computed on gross | `vat_amount ≠ round(net × rate, 2)` |
| missing_purchase_order | 1.5 % | PO reference omitted, stand-alone invoice without PO | `po_reference` empty where one is required |
| goods_receipt_discrepancy | 1.5 % | short delivery billed in full, rejected units billed | invoiced quantity > accepted quantity |
| invoice_po_amount_mismatch | 2.0 % | unit price above PO, unordered surcharge line | price outside PO ± tolerance, or a line with no PO line |
| invalid_iban | 1.0 % | single-digit typo, missing digit (on the invoice or in the vendor master) | IBAN fails length or mod-97 check |
| missing_supplier_master_data | 5.0 % of suppliers | VAT ID, IBAN, payment terms or BIC missing | required vendor-master field empty |
| delayed_approval | 3.5 % | approver inactivity, concentrated on the CC-1200 maintenance approver | approval open longer than the 5-day SLA |
| rework_loop | 1.5 % planted (+ emergent) | data-entry error that has to be re-validated | case contains "Invoice validated" more than once |
| overdue_invoice | 1.0 % planted (+ emergent) | invoice stalled in the inbox | paid after due date, or unpaid and due before the snapshot |
| incorrect_invoice_reference | 1.2 % | another supplier's PO, transposed digits (non-existent PO) | PO reference not an existing PO of the same supplier |
| duplicate_payment_reference | 1.0 % of payments | old reference reused, reference re-keyed in the same run | payment reference used by an earlier payment |
| inconsistent_supplier_information | 1.2 % (+ emergent) | legal name differs, VAT ID differs, IBAN differs from master, unverified bank-change request | invoice or vendor master disagrees with the registered supplier |
| missing_goods_receipt | 1.2 % | goods receipt never posted | goods-PO invoice whose delivery has no goods receipt |
| incorrect_line_item_totals | 1.2 % | line net overstated, header total not the sum of lines | line or header arithmetic wrong |

Every planted error gets one `GroundTruthRecord` with: category, affected
entity (type and ID), related entity IDs, description, expected detection
target, detection rule, severity, injection method, relevant fields, expected
and actual value, whether it is independently detectable (always true), which
other labels it interacts with, and whether the simulated as-is AP team caught
it (`baseline_detected`).

### Planted versus emergent labels

* **Data errors** (VAT, IBAN, references, duplicates, quantities, ...) are
  labelled at the moment they are injected (`planted = true`).
* **Outcome categories** — `overdue_invoice`, `rework_loop` and part of
  `inconsistent_supplier_information` — also happen *as a consequence* of other
  problems: an invoice put on hold for a missing PO may be paid late; any
  exception forces a re-validation. These are labelled exhaustively after the
  simulation with `planted = false` and
  `injection_method = "emergent:<cause>"`, so a detector is neither punished
  for finding them nor rewarded for missing them.
* **Delayed approvals are only ever planted.** Natural approval waits are
  capped below the SLA, so every SLA breach in the data has a label.

### Interacting errors

Three combination invoices carry two planted categories at once (PO price
mismatch with a wrong VAT amount; wrong line totals with an invalid IBAN; a
wrong VAT rate with inconsistent supplier details), and emergent labels point
at their cause. All such relationships are recorded symmetrically in `interacts_with`
(166 of 283 labels in the default dataset have at least one link).

### Default results (seed 42)

283 ground-truth records cover all 16 categories (`data/ground_truth/manifest.json`):

| Category | Records | Planted | Emergent |
|---|---:|---:|---:|
| delayed_approval | 24 | 24 | 0 |
| duplicate_invoice | 14 | 14 | 0 |
| duplicate_payment_reference | 7 | 7 | 0 |
| goods_receipt_discrepancy | 11 | 11 | 0 |
| inconsistent_supplier_information | 15 | 10 | 5 |
| incorrect_invoice_reference | 9 | 9 | 0 |
| incorrect_line_item_totals | 10 | 10 | 0 |
| incorrect_vat_amount | 12 | 12 | 0 |
| incorrect_vat_rate | 12 | 12 | 0 |
| invalid_iban | 8 | 8 | 0 |
| invoice_po_amount_mismatch | 15 | 15 | 0 |
| missing_goods_receipt | 9 | 9 | 0 |
| missing_purchase_order | 11 | 11 | 0 |
| missing_supplier_master_data | 6 | 6 | 0 |
| overdue_invoice | 31 | 7 | 24 |
| rework_loop | 89 | 11 | 78 |
| **Total** | **283** | **176** | **107** |

The simulated as-is team caught 186 of the labelled problems before payment;
the rest went through, which is what later stages should improve on.

## 5. The simulated as-is AP team

The event log is not drawn from a fixed list of paths. Each invoice is pushed
through a small simulation of the current, manual process:

* **Intake.** Received by e-mail, portal, post or EDI, registered, supplier
  identified, validated. Scans and paper take longer to register. Some planted
  invoices stall in the inbox for weeks.
* **Checks.** The team catches each planted problem with a category-specific
  probability (for example, duplicates with an exact number are usually
  caught; a VAT computed on gross often is not). When caught, an exception is
  raised, the invoice goes on hold, the supplier is contacted (DE or EN e-mail),
  a reply arrives after a realistic delay and the invoice is corrected or
  rejected. There are also false positives (unnecessary clarification) and
  plain data-entry rework.
* **Matching.** Goods invoices are matched to PO and goods receipt; service
  invoices to the PO.
* **Approval.** Level 1 is the cost-centre approver; level 2 is added at
  ≥ 10,000 EUR and level 3 at ≥ 50,000 EUR. Goods invoices that match cleanly
  only need approval at ≥ 25,000 EUR or when a variance was accepted. A
  reminder is sent at the 5-day SLA, and escalation happens after 10 days. The
  maintenance approver (cost centre CC-1200) is the deliberate bottleneck and
  holds at least 40 % of all delayed approvals.
* **Payment.** Invoices are posted and paid in the next Tuesday/Friday run,
  taking early-payment discount where the terms offer one. A payment to an
  invalid vendor-master IBAN is returned by the bank and re-paid after the
  master is fixed. A fraudulent bank-change request from a look-alike domain is
  part of the inconsistent-supplier scenarios.
* **Snapshot.** The simulation stops at 23:59:59 on the snapshot date. Work in
  progress at that moment stays open (awaiting approval, on hold, scheduled,
  unpaid), so the status chatbot in Stage 7 has real open cases.

Default result: 7,584 events, 52 distinct process variants, no single variant
above 60 % of cases, and every invoice is a case.

## 6. Correspondence

E-mails and support tickets are rendered from DE and EN templates
(`stage1/communications.py`) with the facts of the case filled in, using
German formatting for German text. Most come directly from the simulation
(supplier queries, reminders, corrections, payment advice, bank-change
requests); a guaranteed share (at least 8 %) are routine payment-status
enquiries, so Stage 7 has realistic questions to answer. Because one supplier
query usually produces a reply, the number of e-mails written (675) is higher
than the configured base (420). About 82 % of e-mails are in German.

The true invoice and supplier behind each e-mail and ticket are stored only in
`ground_truth/communication_links/` so that Stage 5/7 extraction can be
evaluated without the operational text containing the answer.

## 7. Separation of ground truth

* **On disk.** Operational tables are written under `data/raw/<table>/`;
  labels, communication links, generation metadata and quality reports under
  `data/ground_truth/`. No operational table has a label column; labels are
  only in `GroundTruthRecord` and `CommunicationLink`.
* **In code.** `load_operational()` reads only `raw/` and raises
  `GroundTruthAccessError` if pointed at a `ground_truth` path.
  `load_ground_truth()` must be called explicitly (evaluation code only).
* **Tests enforce it.** Tests check that no file under `raw/` has label-like
  columns or contains any ground-truth ID or the words "planted" or "ground
  truth"; that sample invoice documents contain no labels; and that no package
  outside `data_generation` and `config` mentions `ground_truth`,
  `planted_errors` or `load_ground_truth` in its source.
* **Leakage check.** The quality report also scans every operational text
  field (e-mail bodies, ticket descriptions, comments, references) for
  label-like wording.

## 8. Quality report and oracle

`build_quality_report()` (`stage1/quality.py`) runs on every generation and is
saved to `data/ground_truth/quality_reports/quality_report.{json,md}`. It
reports record counts against the Stage 1 minimums, duplicate primary keys,
missing values per column, referential integrity, date consistency, financial
calculations, ground-truth coverage and leakage.

The key idea is that **findings are split into expected and unexpected**:

* *Expected* findings are explained by a ground-truth label (for example, a
  broken PO reference that is a planted `incorrect_invoice_reference`).
* *Unexpected* findings are **generator defects**. The report status is PASS
  only when there are zero generator defects and every minimum is met; the CLI
  exits with code 1 otherwise.

An independent **oracle** (`observe_issues`) re-derives every category from
the operational tables alone, using the detection rules above, and compares
the result with the labels in both directions. Every label must be observable
in the data, and every observable issue must have a label. A perfect detector
therefore scores precision = recall = 1; a test proves this, and another test
proves the oracle notices tampering (a changed VAT amount or a deleted label).

Default dataset result: **PASS, 0 generator defects, 0 oracle disagreements,
0 leakage findings, all 16 categories represented.** The same holds for seeds
1, 7 and 2026, for custom sizes, and for a 2,500-invoice run.

## 9. Reproducibility

* Same configuration and seed give the same business records, verified by a
  test that regenerates the dataset and compares it field by field, and by a
  test that the committed `data/` equals the generator's output for the
  configuration recorded in `data/raw/manifest.json`.
* No wall-clock time is used in business records. Run information that does
  change (timestamp, Python and package versions, platform) is kept only in
  `ground_truth/generation_metadata/run_metadata.json`.
* CSV files are byte-reproducible; their SHA-256 hashes are in the manifest.
  Parquet files are logically identical across runs, but their bytes depend
  on the pyarrow version, so no Parquet hash is recorded.
* A different seed produces different data (tested).

## 10. Output formats

* **CSV (baseline, always written)**: UTF-8, header row, ISO dates, dot
  decimals, empty string = null, lists stored as `;`-separated strings.
* **Parquet (when pyarrow is installed)**: typed columns (decimal128 for
  money, date32, timestamp, boolean), snappy compression; readable with pandas.
* **Manifest** `data/raw/manifest.json`: dataset name, synthetic flag and
  disclaimer, generator version, seed, period, full configuration, record
  counts, per-table file paths, CSV hashes and column schema.
* **Sample invoice documents** in `data/invoices/stage1_samples/`: for 12
  invoices, a JSON field record, a German/English text rendering of the printed
  invoice and, for XRechnung invoices, a simplified UBL 2.1 XML file. They are
  realistic inputs for Stage 5, not legally complete XRechnung files, and are
  regenerated from the same seed.

## 11. Limitations

* The data is synthetic. Distributions (amounts, delays, catch rates) are
  plausible design choices, not estimates from real companies; results from
  later stages show what TransmutIQ does on this dataset, not on a real business.
* Sample UBL files are simplified and are not validated against the official
  XRechnung schematron. True PDF/ZUGFeRD and scanned images are Stage 5 work.
* FX rates are fixed and fictional.
* Only one company and one ERP shape are modelled.
