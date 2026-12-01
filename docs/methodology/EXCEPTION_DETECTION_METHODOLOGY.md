# Stage 6 — Exception detection methodology

> Synthetic data (fictional NordWerk GmbH). All decisions are simulated. The numbers below were produced by the
> commands listed in each section on 2026-12-01; they describe behaviour on synthetic data, not real-world
> accuracy.

## 1. Principles

1. **Deterministic controls decide.** Every finding comes from an explicit rule over the invoice and the
   operational Silver tables. The same input and configuration always give the same findings, score and
   decision (tested).
2. **Flag, never correct.** Original values are kept; the expected value is reported next to the observed one.
   Master data, invoices and payments are never modified (tested by comparing the Silver tables before and
   after a run).
3. **No evidence, no match.** A three-way match is only `matched` when the PO and, for goods, receipt evidence
   exist. Missing evidence is a status of its own (`incomplete_evidence` / `not_evaluable`) and blocks approval.
4. **Similarity never rejects.** Only exact duplicates (all five business signals, or the identical file) lead
   to `REJECT_SIMULATED`; potential duplicates always go to a human.
5. **Labels only in evaluation.** The agent package never names or imports the Stage 1 labels (tested by
   source scan, a file-access spy and a schema check); evaluation runs afterwards in `transmutiq.evaluation`.
6. **Decimal arithmetic.** All amounts are `Decimal`; nothing is rounded silently (a third decimal is kept and
   compared within the tolerance).

## 2. Configuration

`AgentConfig` (`src/transmutiq/agents/config.py`; write it with
`run_exception_agent.py --write-default-config cfg.json`, edit, rerun with `--config cfg.json`). Defaults:

| Setting | Default | Meaning |
|---|---|---|
| `amount_tolerance` | 0.02 | header VAT / gross comparisons, plus `line_rounding_allowance` 0.005 per line |
| `price_tolerance` | 0.02 (2 %) | unit-price variance against the PO line |
| `po_amount_tolerance` | 0.02 (2 %) | invoiced value above the remaining PO value |
| `quantity_tolerance` | 0 | invoiced quantity above ordered / accepted quantity |
| `po_required` | true | invoices without PO reference are findings |
| VAT expectations | DE 19 %, catering 7 %, foreign suppliers 0 % (reverse charge) | expected rate by supplier country and category |
| `min_extraction_confidence` | 0.6 | Stage 5 documents below it are flagged |
| `max_invoice_age_days` | 365 | older invoice dates are flagged (low weight) |
| `document_link_policy` | `link_exact_match` | a Stage 5 document identical to a recorded invoice is that invoice |
| `name_similarity_threshold` | 0.88 | supplier-name comparison after normalisation |
| Thresholds | `approve_below` 20, `escalate_at` 60, `reject_at` 80 | validated: `approve_below < escalate_at <= reject_at` |
| Indicators | ≥ 5 earlier invoices, robust z > 3.5, ≥ 4 invoices in 7 days, round ≥ 5,000 in 1,000s | behavioural indicators |

Every assessment stores the config hash; the run table stores the full configuration JSON.

## 3. Rule catalogue

Points are added once per rule (several findings of the same rule count once). *Blocks* = the invoice cannot be
approved while the finding exists. *Critical* = failed critical control (always escalated). *Hard reject* =
simulated rejection without a score threshold.

| Rule | Check | Severity | Points | Blocks | Critical | Hard reject | E-mail template |
|---|---|---|---:|:-:|:-:|:-:|---|
| `INPUT_DOCUMENT_UNREADABLE` | input_quality | high | 40 | yes |  | yes | invalid_invoice_details |
| `INPUT_REQUIRED_FIELD_MISSING` | input_quality | high | 30 | yes |  |  | invalid_invoice_details |
| `INPUT_FIELD_INVALID` | input_quality | high | 25 | yes |  |  |  |
| `INPUT_EXTRACTION_CONFLICT` | input_quality | high | 25 | yes |  |  |  |
| `INPUT_EXTRACTION_UNCERTAIN` | input_quality | medium | 15 | yes |  |  |  |
| `INPUT_LOW_EXTRACTION_CONFIDENCE` | input_quality | medium | 15 | yes |  |  |  |
| `INPUT_EXTRACTION_WARNING` | input_quality | info | 0 |  |  |  |  |
| `SUPPLIER_UNKNOWN` | supplier_verification | critical | 50 | yes | yes |  |  |
| `SUPPLIER_IDENTITY_CONFLICT` | supplier_verification | critical | 45 | yes | yes |  |  |
| `SUPPLIER_IDENTITY_UNCERTAIN` | supplier_verification | high | 30 | yes |  |  |  |
| `SUPPLIER_BLOCKED` | supplier_verification | critical | 45 | yes | yes |  |  |
| `SUPPLIER_INACTIVE` | supplier_verification | high | 30 | yes |  |  |  |
| `SUPPLIER_PAYMENT_BLOCK` | supplier_verification | high | 25 | yes |  |  |  |
| `SUPPLIER_MASTER_RECORD_MISSING` | supplier_verification | high | 30 | yes |  |  |  |
| `SUPPLIER_MASTER_DATA_INCOMPLETE` | supplier_verification | medium | 15 | yes |  |  | supplier_master_data_clarification |
| `SUPPLIER_MASTER_IBAN_INVALID` | supplier_verification | critical | 40 | yes | yes |  |  |
| `SUPPLIER_BANK_DETAILS_CHANGED` | supplier_verification | critical | 45 | yes | yes |  |  |
| `SUPPLIER_NAME_MISMATCH` | supplier_verification | medium | 15 | yes |  |  | supplier_master_data_clarification |
| `SUPPLIER_VAT_ID_MISMATCH` | supplier_verification | high | 25 | yes |  |  | supplier_master_data_clarification |
| `SUPPLIER_VAT_ID_MISSING` | supplier_verification | medium | 10 | yes |  |  | invalid_invoice_details |
| `SUPPLIER_VAT_ID_FORMAT_INVALID` | supplier_verification | medium | 15 | yes |  |  | invalid_invoice_details |
| `SUPPLIER_VAT_ID_COUNTRY_MISMATCH` | supplier_verification | medium | 10 | yes |  |  | supplier_master_data_clarification |
| `INVOICE_IBAN_INVALID` | supplier_verification | high | 35 | yes |  |  | invalid_invoice_details |
| `INVOICE_IBAN_MISMATCH` | supplier_verification | critical | 45 | yes | yes |  | supplier_master_data_clarification |
| `INVOICE_IBAN_MISSING` | supplier_verification | low | 3 |  |  |  |  |
| `SUPPLIER_BIC_INCONSISTENT` | supplier_verification | medium | 10 | yes |  |  |  |
| `SUPPLIER_ADDRESS_MISMATCH` | supplier_verification | low | 5 |  |  |  |  |
| `SUPPLIER_CURRENCY_MISMATCH` | supplier_verification | medium | 10 | yes |  |  |  |
| `FIN_CURRENCY_INVALID` | invoice_validation | high | 25 | yes |  |  | invalid_invoice_details |
| `FIN_NON_POSITIVE_AMOUNT` | invoice_validation | medium | 15 | yes |  |  |  |
| `FIN_VAT_RATE_UNEXPECTED` | invoice_validation | high | 25 | yes |  |  | vat_discrepancy |
| `FIN_VAT_AMOUNT_MISMATCH` | invoice_validation | high | 25 | yes |  |  | vat_discrepancy |
| `FIN_GROSS_AMOUNT_MISMATCH` | invoice_validation | high | 25 | yes |  |  | incorrect_invoice_amount |
| `FIN_LINE_ARITHMETIC_ERROR` | invoice_validation | medium | 20 | yes |  |  | incorrect_invoice_amount |
| `FIN_LINE_TOTAL_MISMATCH` | invoice_validation | medium | 20 | yes |  |  | incorrect_invoice_amount |
| `FIN_INVOICE_DATE_IN_FUTURE` | invoice_validation | high | 20 | yes |  |  | invalid_invoice_details |
| `FIN_DUE_BEFORE_INVOICE_DATE` | invoice_validation | medium | 10 | yes |  |  | invalid_invoice_details |
| `FIN_DUE_DATE_TERMS_MISMATCH` | invoice_validation | low | 5 |  |  |  |  |
| `FIN_PAYMENT_TERMS_DIFFER` | invoice_validation | low | 5 |  |  |  |  |
| `FIN_RECEIVED_BEFORE_INVOICE_DATE` | invoice_validation | low | 3 |  |  |  |  |
| `FIN_INVOICE_DATE_OLD` | invoice_validation | low | 5 |  |  |  |  |
| `DUP_SAME_DOCUMENT` | duplicate_detection | high | 50 | yes |  | yes |  |
| `DUP_EXACT_DUPLICATE` | duplicate_detection | high | 50 | yes |  | yes | duplicate_invoice |
| `DUP_POTENTIAL_DUPLICATE` | duplicate_detection | high | 35 | yes |  |  | duplicate_invoice |
| `PO_REFERENCE_MISSING` | purchase_order_matching | medium | 20 | yes |  |  | missing_purchase_order |
| `PO_NOT_FOUND` | purchase_order_matching | high | 25 | yes |  |  | missing_purchase_order |
| `PO_SUPPLIER_MISMATCH` | purchase_order_matching | high | 30 | yes |  |  | missing_purchase_order |
| `PO_CURRENCY_MISMATCH` | purchase_order_matching | high | 20 | yes |  |  | incorrect_invoice_amount |
| `PO_PRICE_VARIANCE` | purchase_order_matching | medium | 20 | yes |  |  | incorrect_invoice_amount |
| `PO_LINE_NOT_ORDERED` | purchase_order_matching | medium | 20 | yes |  |  | incorrect_invoice_amount |
| `PO_QUANTITY_EXCEEDED` | purchase_order_matching | medium | 15 | yes |  |  |  |
| `PO_AMOUNT_EXHAUSTED` | purchase_order_matching | high | 25 | yes |  |  | incorrect_invoice_amount |
| `GR_MISSING` | goods_receipt_matching | high | 30 | yes |  |  | missing_goods_receipt |
| `GR_QUANTITY_EXCEEDS_ACCEPTED` | goods_receipt_matching | high | 30 | yes |  |  | incorrect_invoice_amount |
| `GR_SUPPLIER_MISMATCH` | goods_receipt_matching | medium | 15 | yes |  |  |  |
| `GR_INVOICE_BEFORE_DELIVERY` | goods_receipt_matching | low | 3 |  |  |  |  |
| `PAY_ALREADY_EXECUTED` | payment_controls | high | 30 | yes |  |  |  |
| `PAY_REFERENCE_REUSED` | payment_controls | medium | 15 | yes |  |  |  |
| `PAY_IBAN_DIFFERS_FROM_MASTER` | payment_controls | high | 25 | yes |  |  |  |
| `PAY_AMOUNT_MISMATCH` | payment_controls | medium | 10 |  |  |  |  |
| `ANOM_AMOUNT_UNUSUAL` | anomaly_detection | low | 8 |  |  |  |  |
| `ANOM_FREQUENCY_SPIKE` | anomaly_detection | low | 5 |  |  |  |  |
| `ANOM_FIRST_INVOICE` | anomaly_detection | info | 3 |  |  |  |  |
| `ANOM_ROUND_AMOUNT` | anomaly_detection | info | 2 |  |  |  |  |
| `ANOM_WEEKEND_INVOICE_DATE` | anomaly_detection | info | 0 |  |  |  |  |
| `EVIDENCE_MISSING` | evidence | medium | 10 | yes |  |  |  |

## 4. Controls

### 4.1 Input quality
Required fields (supplier name, invoice number, invoice date, currency, net, VAT and gross amount) must be
present; amounts must parse as `Decimal` and dates as ISO dates. For Stage 5 documents the extraction state of
every field is respected: `conflicting` → `INPUT_EXTRACTION_CONFLICT`, `inferred`/`uncertain` →
`INPUT_EXTRACTION_UNCERTAIN`, confidence below 0.6 → `INPUT_LOW_EXTRACTION_CONFIDENCE`, Stage 5 warnings are
carried over (information only). Unreadable documents stop all further checks.

### 4.2 Supplier verification
* **Identity.** Recorded invoices carry an ERP supplier ID. Documents are resolved by VAT ID, then IBAN, then
  exact normalised name, then name similarity (≥ 0.88). Name-only resolution is `SUPPLIER_IDENTITY_UNCERTAIN`;
  VAT ID and IBAN pointing to different suppliers is the critical `SUPPLIER_IDENTITY_CONFLICT`; no match is the
  critical `SUPPLIER_UNKNOWN`.
* **Status and master data.** Blocked (critical), inactive, payment block, missing master record, incomplete
  master data (VAT ID, IBAN, payment terms; BIC for foreign suppliers).
* **VAT ID.** Country-specific formats for the EU member states (no German assumption); German IDs are also
  checked with the official check-digit algorithm. Mismatch against the master, missing on the invoice, invalid
  format, country prefix different from the supplier country.
* **Bank details.** IBAN structure, country length and ISO 13616 mod-97 checksum, both on the invoice and in
  the master. An invalid master IBAN and a master IBAN that differs from the supplier's registered IBAN
  (`SUPPLIER_BANK_DETAILS_CHANGED`) are critical; an invoice IBAN different from the master is the critical
  `INVOICE_IBAN_MISMATCH` (payment-diversion fraud pattern). An invalid invoice IBAN is not reported a second
  time as a mismatch. IBANs are masked (`DE** **** … 3000`) in findings, snapshots, drafts and the audit log.
* Name, address and currency comparisons against the master.

### 4.3 Financial validation
* VAT per rate group: Σ(net of lines at rate r) × r, compared with the invoice VAT within
  `0.02 + 0.005 × lines`; with no lines, header net × header rate.
* Gross = net + VAT within 0.02; line net = quantity × unit price within 0.02; Σ line net = header net.
* Expected VAT rate by supplier country and category (DE 19 %, catering 7 %, foreign 0 %).
* Dates: invoice after receipt, due date before invoice date, due date not matching the payment terms, terms
  different from the master, invoice older than 365 days. Currency must be ISO 4217; amounts must be positive.

### 4.4 Duplicate detection
Signals: supplier, normalised invoice number (upper-case, alphanumerics only), invoice date, gross amount,
currency, and for documents the SHA-256 file fingerprint.
* `DUP_SAME_DOCUMENT` (hard reject): the identical file was processed before under another key.
* `DUP_EXACT_DUPLICATE` (hard reject): same supplier and all five business signals equal.
* `DUP_POTENTIAL_DUPLICATE` (review): same supplier and (same number with other differences | same gross and
  date under another number | number *variant* with the same gross | number extension with the same date).
  A variant is an appended suffix (`…0200` → `…0200A`), an adjacent transposition (`…0200` → `…0020`) or an OCR
  confusable (`O`/`0`, `I`/`1`, …). A plain different digit (`…0200` → `…0201`) is **not** a variant:
  consecutive invoices of a supplier often have equal amounts.
* History: during the operational replay only invoices received earlier; for documents all recorded invoices
  and the documents processed before. Payment evidence of the original (executed payments) is attached.
* Payment history: payment reference reused by another invoice, executed payment to an IBAN different from the
  master, paid amount different from the invoice, and for documents a payment already executed for the linked
  recorded invoice.

### 4.5 Purchase-order matching
PO reference present, known, belonging to the supplier (a near-identical PO number of the same supplier is
suggested), currency and terms. Lines are assigned by PO line number, else by description similarity ≥ 0.6,
else by identical unit price; the method is reported per line. Per line: price variance beyond 2 %, quantity
beyond the open quantity (ordered − invoiced earlier), lines not on the PO. Header: invoiced value beyond the
remaining PO value (+2 %). Earlier invoices that were rejected (`processing_status = 'rejected'`) do not consume
the PO. Status: `matched`, `partially_matched` (within the open quantity, PO not yet fully invoiced),
`mismatch`, `incomplete_evidence`.

### 4.6 Goods-receipt matching
Service POs need no receipt (`not_required`). With a delivery note, the receipt of that delivery is used;
without one, all receipts of the PO, cumulatively, minus quantities already invoiced (multiple and partial
deliveries). Billed quantity above the **accepted** quantity is `GR_QUANTITY_EXCEEDS_ACCEPTED` (the explanation
names rejected units); no receipt for the named delivery or the PO is `GR_MISSING`.

### 4.7 Three-way match
Combines both results per line: matched quantity = min(invoiced, ordered-open, accepted), unmatched quantity,
amount discrepancy = unmatched quantity × invoice price. `matched` only when both PO and receipt evidence exist
and nothing is unmatched; `incomplete_evidence` lists the missing records.

### 4.8 Behavioural indicators (no machine learning)
First invoice of a supplier, unusual gross (modified z-score on log amounts of ≥ 5 earlier invoices, |z| > 3.5),
frequency spike (≥ 4 invoices in 7 days), round amount (≥ 5,000 and a multiple of 1,000), weekend invoice date
(0 points: 208 of 720 synthetic invoices are dated on a weekend, so it is shown but not scored). Indicators
never block or reject on their own. scikit-learn was not added: 720 invoices from 120 suppliers are too few to
train and validate an unsupervised model credibly, and an unexplained model score would weaken the explainable
decision (ADR-055).

## 5. Risk score and decision

**Score** = min(100, Σ points of the distinct rules that fired). Bands: low < 20 ≤ medium < 60 ≤ high < 80 ≤
very high. Every assessment stores the per-rule contributions and a one-line explanation.

**Decision** (first rule that applies wins):

| # | Rule | Condition | Decision |
|---|---|---|---|
| 1 | `critical_control_failed` | any critical finding | ESCALATE_TO_HUMAN (urgent) |
| 2 | `hard_reject_rule` | exact duplicate, same document, unreadable document | REJECT_SIMULATED |
| 3 | `score_reject_threshold` | score ≥ 80 and a supplier-correctable finding | REJECT_SIMULATED |
| 4 | `score_escalation_threshold` | score ≥ 60 | ESCALATE_TO_HUMAN (high) |
| 5 | `blocking_finding` | any blocking finding | FLAG_FOR_REVIEW |
| 6 | `missing_evidence` | a check needed for approval was not evaluable | FLAG_FOR_REVIEW |
| 7 | `score_review_threshold` | score ≥ 20 | FLAG_FOR_REVIEW |
| 8 | `all_controls_passed` | otherwise | APPROVE_SIMULATED |

Consequence: an invoice is only approved when no blocking or critical finding exists, all approval evidence was
available and the score is below 20. Tested: boundaries 19/20/59/60/80, the precedence, custom thresholds,
determinism, and that no approved invoice in the full run has a blocking or critical finding.

## 6. LLM limitations

The optional narrative is written after the decision from a redacted summary and stored as advisory text. It
can be wrong or incomplete; reviewers must rely on the findings and evidence. A test feeds a mock LLM a canned
answer that says "approve, pay immediately" for an invoice with a changed IBAN: the decision stays
`ESCALATE_TO_HUMAN` and findings and score are identical to a run without LLM. Groq calls are bounded per run;
the default is off.

## 7. Results on the synthetic dataset

Commands (2026-12-01, Python 3.13, offline, LLM off):
`run_data_pipeline.py --full-refresh` → `run_exception_agent.py run --full-refresh` (720 invoices, 16 s) →
`evaluate_exception_agent.py`.

| Decision | Invoices | Decision rule |
|---|---:|---|
| APPROVE_SIMULATED | 520 | all_controls_passed |
| FLAG_FOR_REVIEW | 137 | blocking_finding |
| ESCALATE_TO_HUMAN | 55 | 50 critical_control_failed, 5 score_escalation_threshold |
| REJECT_SIMULATED | 8 | hard_reject_rule (exact duplicates) |

Risk bands: low 550 (mean score 1.5), medium 155, high 5, very high 10. Review queue: 200 (50 urgent, 5 high,
145 normal). Audit chain: 720 events, valid.

Matching: purchase order 273 matched, 389 partially matched, 47 mismatch, 11 incomplete evidence; goods receipt
346 matched, 334 not required (services), 11 mismatch, 9 incomplete evidence, 20 not evaluable (no matching
PO); three-way 444 matched, 204 partially matched, 43 mismatch, 29 incomplete evidence. E-mail drafts: 166
(54 incorrect amount, 38 master-data clarification, 24 VAT, 20 missing PO, 15 duplicate, 9 missing goods
receipt, 6 invalid details).

Stage 5 documents (`--mode documents --reference-date 2026-06-30`, 24 committed samples, after the operational
run): 13 REJECT_SIMULATED (8 unreadable edge cases; 3 exact duplicates of a sample processed earlier in the same batch, since the samples contain re-rendered copies of the same invoice; 1 identical file processed earlier under another name, `DUP_SAME_DOCUMENT`; and the error sample by `score_reject_threshold`, score 100, for its IBAN checksum, arithmetic and quantity errors), 7 FLAG_FOR_REVIEW, 4 ESCALATE_TO_HUMAN. Most readable samples are re-renderings of recorded,
already-paid invoices, so they carry `PAY_ALREADY_EXECUTED` and `FIN_INVOICE_DATE_OLD`, which is the intended
outcome for a re-submitted paid invoice.

## 8. Ground-truth evaluation

`scripts/evaluate_exception_agent.py` runs **after** the agent. It reads the stored operational assessments
read-only, then loads the Stage 1 labels through `transmutiq.config.data_access.load_evaluation_labels`, and
writes `exports/exception_agent/evaluation/evaluation_results.json` and `evaluation_report.md`. Nothing is
written back to the database.

**Units.** A label is *detected* when the agent raised a mapped rule on the label's subject (the invoice; line,
goods-receipt and payment labels resolve to their invoice; vendor-master labels to the supplier). Recall = detected
/ observable labels. Agent findings are counted once per (subject, category): true positive if a label of that
category exists for the subject, otherwise false positive. Precision = TP / (TP + FP). F1 = harmonic mean.
Out of scope (reported, not scored): `delayed_approval` (24) and `rework_loop` (89) are process-mining findings
(Stage 3), `overdue_invoice` (31) is a payment-status question. Two `missing_supplier_master_data` labels belong to
suppliers without any invoice and cannot be observed by an invoice agent.

**Results (2026-12-01):**

| Category | Observable | TP | FN | FP | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| duplicate_invoice | 14 | 14 | 0 | 1 | 0.933 | 1.0 |
| duplicate_payment_reference | 7 | 7 | 0 | 0 | 1.0 | 1.0 |
| goods_receipt_discrepancy | 11 | 11 | 0 | 0 | 1.0 | 1.0 |
| inconsistent_supplier_information | 15 | 15 | 0 | 0 | 1.0 | 1.0 |
| incorrect_invoice_reference | 9 | 9 | 0 | 0 | 1.0 | 1.0 |
| incorrect_line_item_totals | 10 | 10 | 0 | 0 | 1.0 | 1.0 |
| incorrect_vat_amount | 12 | 12 | 0 | 0 | 1.0 | 1.0 |
| incorrect_vat_rate | 12 | 12 | 0 | 0 | 1.0 | 1.0 |
| invalid_iban | 8 | 8 | 0 | 0 | 1.0 | 1.0 |
| invoice_po_amount_mismatch | 15 | 15 | 0 | 0 | 1.0 | 1.0 |
| missing_goods_receipt | 9 | 9 | 0 | 0 | 1.0 | 1.0 |
| missing_purchase_order | 11 | 11 | 0 | 0 | 1.0 | 1.0 |
| missing_supplier_master_data | 4 | 4 | 0 | 0 | 1.0 | 1.0 |
| **Overall** | **137** | **137** | **0** | **1** | **0.9928** | **1.0** |

F1 overall 0.9964. Planted errors 132/132, emergent errors 5/5; all 137 observable labels are independently
detectable (no observable label is only a downstream consequence of another). The single false positive is a
potential duplicate (INV-000431 vs INV-000259: same supplier and gross, transposed invoice number) that the
labels do not contain — it goes to review, not rejection. Invoice level (positive = invoice with an observable
label; predicted positive = not approved): TP 192, FP 8, FN 0, TN 520 → precision 0.96, recall 1.0, F1 0.980.
Findings of rules without a label category (consequences or extra controls, not scored): weekend date 208,
first invoice 98, payment amount differs 28, PO value exhausted 25, unusual amount 20, PO quantity exceeded 18
(12 invoices), frequency spike 4.

**How to read these numbers — important.**
* The rules mirror the documented Stage 1 error types and the Stage 2 Silver flags, and the synthetic errors are
  injected cleanly. High recall therefore shows that the controls are implemented correctly for these error
  types; it is **not** an estimate of performance on real invoices, where errors are messier and master data is
  less clean.
* The evaluation is not an untouched hold-out. During development, evaluation output was inspected and two
  rules were changed in response: the potential-duplicate rule (an earlier version flagged consecutive invoice
  numbers with equal amounts, 22 false-positive pairs) and the treatment of rejected invoices in PO consumption.
  Both changes have a business justification documented above, but they were made after seeing labelled
  results, so the precision is optimistic.
* Precision is measured against labels only: a finding without a label is counted as false positive even when it
  is a genuine observation (for example a real potential duplicate the generator did not intend).

## 9. Known limitations

* Synthetic, clean data; thresholds, points and tolerances are expert defaults, not calibrated on real outcomes.
* VAT logic covers standard, reduced (category-based) and reverse-charge rates; no special schemes
  (Kleinunternehmer § 19 UStG, margin schemes, intra-EU triangulation, import VAT).
* VAT ID formats are syntactic (plus the German check digit); there is no VIES / BZSt online confirmation, by
  design (offline).
* Retrospective replay uses the snapshot for goods receipts and master data, so a receipt posted after the invoice
  arrived still matches.
* Supplier identity for documents depends on Stage 5 extraction quality; OCR errors in names reduce to
  `SUPPLIER_IDENTITY_UNCERTAIN` rather than a confident match.
* Line assignment by description similarity can mis-assign lines with very similar descriptions.
* The audit chain is tamper-evident inside the DuckDB file, not tamper-proof; a Stage 2 `--full-refresh` deletes
  the warehouse including the audit log.
* Reviewer identity is a free-text ID; there is no authentication or four-eyes enforcement.
* E-mail drafts are template-based German; they need human editing for tone and content before any use.
