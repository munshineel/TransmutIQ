# Stage 1 Data Model — NordWerk GmbH (fictional) AP dataset

> All records are **synthetic** and describe a **fictional** company. See
> [`docs/methodology/SYNTHETIC_DATA_METHODOLOGY.md`](../methodology/SYNTHETIC_DATA_METHODOLOGY.md)
> for how they are generated and labelled.

The authoritative definitions are the Pydantic models in
`src/transmutiq/data_generation/stage1/models.py`. Column order, logical types
and nullability for every table are also written to `data/raw/manifest.json`
(operational) and `data/ground_truth/manifest.json` (labels), generated from
those models, so this document and the files cannot silently drift apart.

## 1. Layout on disk

```
data/
├── raw/                                   operational data — what later stages may read
│   ├── manifest.json                      seed, configuration, counts, files, CSV hashes, schemas
│   └── <table>/<table>.csv | .parquet     one folder per table (16 tables)
├── ground_truth/                          evaluation only — never a detection input
│   ├── manifest.json
│   ├── planted_errors/planted_errors.csv | .parquet
│   ├── communication_links/communication_links.csv | .parquet
│   ├── generation_metadata/generation_config.json   deterministic
│   ├── generation_metadata/run_metadata.json        timestamp, versions (non-deterministic)
│   └── quality_reports/quality_report.json | .md
├── invoices/stage1_samples/               12 sample invoice documents (JSON, text, UBL XML)
├── raw/stage0/, ground_truth/stage0/      Stage 0 prototype data (kept unchanged)
└── bronze/ silver/ gold/                  empty until Stage 2
```

Loading: `transmutiq.data_generation.stage1.export.load_operational(Path("data"))`
returns the 16 operational tables as validated models and refuses any
`ground_truth` path. `load_ground_truth()` is for evaluation code only.

## 2. Entity relationships

```
company 1 ─┬─ departments ─── employees (manager_id → employees, department_id → departments)
           │
suppliers ─┼─ supplier_master_records (1:1, vendor master copy; may drift or have gaps)
           │
           ├─ purchase_orders ── purchase_order_line_items
           │        │ (buyer/requester → employees, department_id, cost_center)
           │        └─ goods_receipts ── goods_receipt_line_items (po_line_id → PO lines)
           │
           ├─ invoices ── invoice_line_items (po_line_number → PO line number)
           │     │ po_reference → purchase_orders.po_number (may be empty or wrong: planted)
           │     │ delivery_note_reference → goods_receipts.delivery_note_number
           │     ├─ approvals (employee_id, escalated_to_employee_id → employees)
           │     ├─ payments (supplier_id, iban_used)
           │     └─ process_events (case_id = invoice_id; employee_id, department_id)
           │
           └─ emails, support_tickets (related_supplier_id / related_invoice_id where identifiable)

ground truth:  planted_errors.entity_id / related_entity_ids → any operational table
               communication_links.record_id → emails / support_tickets
```

Referential integrity is checked by `check_integrity()`. The only broken
references in the data are the planted ones (wrong or non-existent PO
references, missing goods receipts), and each is explained by a label.

## 3. Operational tables (default dataset, seed 42)

| Table | Rows | Primary key | Main foreign keys | Notes |
|---|---:|---|---|---|
| company | 1 | company_id | — | Fictional NordWerk GmbH, Bremen; disclaimer column |
| departments | 5 | department_id | head_employee_id | DE and EN names, cost centre |
| employees | 30 | employee_id | department_id, manager_id | role, approval level and limit |
| suppliers | 120 | supplier_id | — | strict: valid VAT ID, IBAN, BIC, postal code |
| supplier_master_records | 120 | master_record_id | supplier_id | ERP vendor master; IBAN may fail checksum, fields may be empty (planted) |
| purchase_orders | 320 | po_id | supplier_id, buyer/requester_employee_id, department_id | goods or services |
| purchase_order_line_items | 585 | po_line_id | po_id | arithmetic always correct |
| goods_receipts | 360 | gr_id | po_id, supplier_id, receiving_employee_id | received = accepted + rejected |
| goods_receipt_line_items | 713 | gr_line_id | gr_id, po_line_id | |
| invoices | 720 | invoice_id | supplier_id; po_reference (soft) | printed totals add up; business errors allowed |
| invoice_line_items | 1,308 | line_id | invoice_id | |
| approvals | 567 | approval_id | invoice_id, employee_id | levels 1–3, reminders, escalations |
| payments | 700 | payment_id | invoice_id, supplier_id | Tue/Fri runs; simulated only |
| emails | 675 | email_id | related_supplier_id, related_invoice_id | DE/EN; `.example` addresses |
| support_tickets | 160 | ticket_id | assigned_employee_id, related_* | |
| process_events | 7,584 | event_id | invoice_id, employee_id, department_id | one case per invoice |

### Key columns and value sets

* **invoices** — `invoice_format`: `xrechnung_xml`, `zugferd_pdf`, `pdf`,
  `scanned_pdf`; `channel`: email, peppol, post, supplier_portal;
  `language`: `de`, `en`; `processing_status`: received, registered,
  in_validation, on_hold, awaiting_approval, approved, posted, paid, rejected;
  `approval_status`: not_required, not_yet_requested, pending, approved, rejected; `payment_status`: unpaid, scheduled, paid,
  payment_failed, not_payable. The supplier name, VAT ID and IBAN *as printed
  on the invoice* are separate columns, so they can differ from the vendor
  master (planted). Amounts: `net_amount`, `vat_amount`, `gross_amount`
  (Decimal, 2 places), `vat_rate` (4 places), `currency` EUR/CHF/GBP.
* **process_events** — `activity` (20 values): Invoice received, Invoice
  registered, Supplier identified, Invoice validated, PO matched, Goods
  receipt matched, Exception detected, Supplier contacted, Internal
  clarification requested, Clarification received, Invoice corrected,
  Approval requested, Approval reminder sent, Approval escalated, Approval
  completed, Invoice rejected, Invoice posted, Payment scheduled, Payment
  completed, Payment failed. Also `outcome`, `exception_category`, `role`,
  `source_system` (AP Email Inbox, E-Invoice Gateway, Scan Service,
  Supplier Portal, ERP, Approval Workflow, Banking Interface (simulated)).
* **approvals** — `approval_level` 1–3, `step_number`, `assigned_at`,
  `decided_at` (empty if pending), `outcome` (approved, rejected, escalated, pending),
  `escalation_status` (none, reminder_sent, escalated).
* **payments** — `payment_reference`, `remittance_information`,
  `scheduled_date`, `payment_date`, `discount_amount`, `status` (scheduled,
  executed, returned), `iban_used`, `simulated_bank_reference`.

### Validation built into the models

* Structural: identifier patterns (`INV-000001`, `SUP-0001`, ...), ISO country
  and currency codes, two-decimal money, positive quantities, `extra="forbid"`
  (unknown columns are rejected), frozen records.
* Arithmetic: document `gross = net + vat`; line `gross = net + vat`;
  goods receipt `received = accepted + rejected`; PO lines
  `net = quantity × unit price`.
* Dates: `due_date ≥ invoice_date`, `received_date ≥ invoice_date`,
  `posting_date ≥ receipt_date`, decision after assignment, payment after
  scheduling, nothing after the snapshot.
* Status consistency: a paid invoice has a payment date; a decided approval has
  an outcome; a closed ticket has `closed_at`; an "Exception detected" event has
  an exception category.
* Business errors that must stay detectable (wrong VAT rate, price above PO,
  missing PO reference, bad IBAN checksum on an invoice or vendor master) are
  **accepted** by the operational models. NordWerk's own controlled records
  (company, employees, supplier onboarding record, PO line arithmetic) are
  validated strictly, including IBAN and German VAT-ID checksums.

## 4. Ground-truth tables

### planted_errors (283 rows)

| Column | Meaning |
|---|---|
| gt_id | `GT-00001` … |
| error_category | one of the 16 categories |
| entity_type, entity_id | the record that carries the error (invoice, invoice_line_item, goods_receipt, supplier_master_record, approval, payment, process_case) |
| related_entity_ids | other records involved (`;`-separated), e.g. the original of a duplicate |
| description | what is wrong, in plain English |
| expected_detection_target | which record and field a detector should flag |
| detection_rule | rule the independent oracle uses |
| severity | low, medium, high, critical |
| planted | true = injected on purpose; false = emergent consequence |
| injection_method | how it was planted, or `emergent:<cause>` |
| relevant_fields | fields involved (`;`-separated) |
| independently_detectable | always true: detectable from operational data alone |
| interacts_with | other gt_ids on related records (symmetric) |
| expected_value, actual_value | the correct and the observed value, where meaningful |
| baseline_detected | whether the simulated as-is AP team caught it (empty when not applicable) |

### communication_links (835 rows)

True supplier and invoice behind every e-mail and support ticket, plus the
scenario that produced it. Used to evaluate entity extraction (Stage 5/7).

## 5. Formats and conventions

* CSV: UTF-8, `\n` line endings, header row, ISO 8601 dates and timestamps,
  dot decimal separator, empty string = null, lists as `;`-separated strings.
  Identifier columns come first, followed by inherited fields (address,
  amounts).
* Parquet: typed (decimal128(18, 2|3|4), date32, timestamp[s], bool, string),
  snappy compression.
* Human-readable text (e-mails, sample invoices) uses German formats when
  `language = de`.

## 6. How later stages should use this

| Stage | Reads | Must not read |
|---|---|---|
| 2 Medallion | `data/raw/*` → Bronze | `data/ground_truth/` |
| 3 Process discovery | `process_events`, e-mails | labels |
| 5 Document intelligence | `data/invoices/stage1_samples/`, invoices | labels (evaluate afterwards) |
| 6 Exception agent | invoices, POs, GRs, vendor master, payments | labels (evaluate afterwards) |
| 7 Chatbot | operational tables | labels, communication links |
| 6/8 Evaluation | `load_ground_truth()` | — |
