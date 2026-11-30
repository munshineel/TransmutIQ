# Stage 0 synthetic data methodology

All data describes the **fictional** company NordWerk GmbH. Supplier names,
addresses, employees, VAT IDs and IBANs are invented (VAT IDs and IBANs carry
valid checksums so later validation logic can be exercised realistically).

## Reproducibility

* `NordWerkGenerator(seed=42)` uses a single `random.Random(seed)` stream and a
  fixed date anchor (2026-01-05), so output never depends on the current date.
* Same seed → byte-identical CSV files (verified by tests and by the SHA-256
  hashes in `data/raw/stage0/manifest.json`).
* Regenerate: `python -m transmutiq.data_generation.generator --seed 42`.

## Record generation (per base invoice)

1. Supplier assigned round-robin (2 invoices per supplier for 20 base invoices).
2. Item, unit price and quantity drawn from category-specific ranges.
3. Purchase order (quantity × unit price) and goods receipt 3–10 days later.
4. Invoice 0–3 days after receipt, received 1–4 days later; due date from the
   supplier's payment terms; standard German VAT 19%.
5. Process events: Invoice Received → (Import E-Invoice | [Scan Document] →
   Manual Data Entry) → Match Purchase Order (if PO referenced) → Request
   Approval → Approve Invoice → Schedule Payment (simulated).

## Planted errors and ground truth

| Error type | Variants (one each) | Ground-truth fields |
|---|---|---|
| `duplicate_invoice` | exact resend; near-duplicate with invoice number formatting changed | `related_id` = original invoice |
| `incorrect_vat` | 16% rate instead of 19%; 19% printed but amount miscalculated | expected vs actual VAT |
| `missing_purchase_order` | no PO reference; reference to a non-existent PO | actual reference |
| `amount_mismatch` | unit price +8% vs PO; billed quantity above goods received | expected vs actual net |
| `delayed_approval` | approval wait 12–20 days (normal 4–40 hours, threshold 5 days) | actual wait in hours |

Errors are planted on ten distinct base invoices (no overlaps); duplicates copy
clean invoices. Labels are written only to `data/ground_truth/stage0/`.

`transmutiq.data_generation.validation.check_ground_truth` acts as an oracle:
it re-derives each error pattern from the operational data and fails if a label
is not observable or if an unlabelled invoice shows a pattern. This verifies
the generator; it is **not** the Stage 6 detection engine, which must work
without access to ground truth.

## Limitations (addressed in Stage 1)

Small volume; single-line invoices and POs; no employees table, e-mails,
support tickets, rework loops or IBAN-change fraud patterns yet.
