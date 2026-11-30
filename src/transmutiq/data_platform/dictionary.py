"""Generate docs/methodology/DATA_DICTIONARY.md from the built warehouse.

Column names, types and order come from DuckDB's information schema, so the
dictionary always matches the implemented tables. Descriptions live in
``DESCRIPTIONS`` (``"table.column"`` overrides ``"column"``); a test fails if any
column of any Bronze, Silver or Gold table is undocumented or if the committed
dictionary is out of date.

    python scripts/generate_data_dictionary.py [--db-path FILE]
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from transmutiq.data_platform.database import Database, open_database
from transmutiq.data_platform.gold import parse_gold_datasets
from transmutiq.data_platform.silver import _BUSINESS_FLAGS, PRIMARY_KEYS

# ---------------------------------------------------------------------------
# Descriptions (business definition included where it matters)
# ---------------------------------------------------------------------------
DESCRIPTIONS: dict[str, str] = {
    # --- lineage ---
    "_source_row_number": "1-based position of the record in the source file (Bronze lineage key).",
    "_source_file": "Source file path relative to the project root, with forward slashes.",
    "_source_format": "Format the record was ingested from: csv or parquet.",
    "_source_checksum": "SHA-256 of the source file at ingestion.",
    "_ingestion_id": "Ingestion run that landed the record (metadata.ingestion_log.ingestion_id).",
    "_ingested_at": "UTC timestamp of the ingestion.",
    "_bronze_row_id": "Lineage: _source_row_number of the Bronze record this row was derived from.",
    # --- identifiers ---
    "company_id": "Company identifier (fictional NordWerk GmbH).",
    "department_id": "Department identifier (DEP-...).",
    "employee_id": "Employee identifier (EMP-....).",
    "supplier_id": "Supplier identifier (SUP-....), the registered supplier.",
    "master_record_id": "ERP vendor master record identifier (SMR-....).",
    "po_id": "Purchase order identifier (PO-......).",
    "po_number": "Purchase order number as printed on documents (45000.....).",
    "po_line_id": "Purchase order line identifier (<po_id>-Lnn).",
    "gr_id": "Goods receipt identifier (GR-......).",
    "gr_number": "Goods receipt document number in the ERP.",
    "gr_line_id": "Goods receipt line identifier.",
    "invoice_id": "Internal invoice identifier (INV-......), one per received invoice document.",
    "invoice_number": "Supplier's own invoice number as printed (kept verbatim, may contain separators).",
    "invoice_number_normalized": "Invoice number upper-cased with all non-alphanumeric characters removed; "
                                 "comparison key for duplicate detection.",
    "line_id": "Invoice line identifier (<invoice_id>-Lnn).",
    "approval_id": "Approval step identifier (APR-......).",
    "payment_id": "Simulated payment identifier (PAY-......).",
    "payment_run_id": "Simulated payment run (Tuesday/Friday runs).",
    "email_id": "E-mail identifier.",
    "thread_id": "E-mail conversation thread identifier.",
    "ticket_id": "Support ticket identifier.",
    "event_id": "Process event identifier.",
    "case_id": "Process case identifier; one case per invoice.",
    # --- company ---
    "legal_name": "Registered legal name.",
    "company.legal_name": "Legal name of the fictional company (NordWerk GmbH).",
    "supplier_master_records.legal_name": "Legal name held in the ERP vendor master (may differ from the registered supplier).",
    "legal_form": "Legal form (GmbH, AG, KG, ...).",
    "street": "Street and house number.",
    "postal_code": "Postal code.",
    "city": "City.",
    "country": "ISO 3166-1 alpha-2 country code.",
    "vat_id": "VAT identification number (USt-IdNr. for German entities).",
    "supplier_master_records.vat_id": "VAT ID held in the vendor master; empty when missing (business anomaly).",
    "commercial_register": "Commercial register entry.",
    "industry_code": "Industry classification code.",
    "industry_description": "Industry description.",
    "founded_year": "Year the company was founded.",
    "employees_total": "Number of employees of the company.",
    "base_currency": "Accounting currency of the company (EUR).",
    "email_domain": "E-mail domain of the company (fictional .example domain).",
    "data_period_start": "First day of the synthetic data period.",
    "data_period_end": "Last day of the synthetic data period.",
    "snapshot_date": "As-of date of the data: open items are open at the end of this day.",
    "disclaimer": "Statement that the company and data are fictional and synthetic.",
    # --- departments / employees ---
    "name": "Department name (English).",
    "name_de": "Department name (German).",
    "cost_center": "Cost centre code (CC-....).",
    "head_employee_id": "Employee heading the department.",
    "location": "Site / location.",
    "first_name": "First name (fictional).",
    "last_name": "Last name (fictional).",
    "email": "E-mail address (fictional .example domain).",
    "phone": "Phone number (fictional).",
    "role": "Organisational role code (ap_clerk, buyer, cost_center_manager, ...).",
    "process_events.role": "Role of the performer as recorded on the event (German job title, 'System' or 'Supplier').",
    "job_title": "Job title (German).",
    "manager_id": "Employee's line manager.",
    "approval_level": "Approval authority level (1-3).",
    "approvals.approval_level": "Approval level required for this step (1-3).",
    "approval_limit_eur": "Maximum invoice amount the employee may approve, in EUR.",
    "hire_date": "Hire date.",
    "is_active": "Whether the employee is active.",
    # --- suppliers / vendor master ---
    "trading_name": "Trading name, if different from the legal name.",
    "is_domestic": "True for German suppliers.",
    "iban": "IBAN in electronic format (no spaces).",
    "supplier_master_records.iban": "IBAN held in the vendor master; may be missing or fail the checksum (business anomaly).",
    "bic": "BIC / SWIFT code.",
    "bank_name": "Bank name (fictional banks).",
    "currency": "ISO 4217 currency code of the record's monetary amounts.",
    "payment_terms_code": "Payment terms code (e.g. NET30, 2/14NET30).",
    "payment_terms_days": "Net payment term in days.",
    "discount_percent": "Cash discount (Skonto) rate as a fraction.",
    "discount_days": "Days within which the cash discount applies.",
    "category": "Supplier category (raw_materials, components, logistics, catering, ...).",
    "emails.category": "Business category of the e-mail (invoice submission, payment enquiry, ...).",
    "support_tickets.category": "Ticket category (payment_status, blocked_invoice, master_data_change, ...).",
    "status": "Supplier status: active, inactive or blocked.",
    "purchase_orders.status": "PO status: open, partially_received, fully_received, closed.",
    "payments.status": "Simulated payment status: scheduled, executed or returned (by the bank).",
    "support_tickets.status": "Ticket status (open, in_progress, waiting_for_reply, resolved, closed).",
    "risk_class": "Supplier risk class (low, medium, high).",
    "created_date": "Date the record was created.",
    "contact_name": "Supplier contact person (fictional).",
    "contact_email": "Supplier contact e-mail (fictional).",
    "contact_phone": "Supplier contact phone (fictional).",
    "preferred_language": "Supplier's preferred correspondence language (de, en).",
    "vendor_account": "ERP vendor (creditor) account number.",
    "company_code": "ERP company code.",
    "reconciliation_account": "General-ledger reconciliation account of the vendor.",
    "payment_method": "Payment method in the vendor master (SEPA or international transfer).",
    "payment_block": "Whether the vendor master has a payment block.",
    "last_changed_date": "Date of the last vendor master change.",
    "last_changed_by": "Employee who last changed the vendor master record.",
    # --- purchasing ---
    "po_type": "PO type: goods (needs a goods receipt) or services.",
    "order_date": "PO order date.",
    "expected_delivery_date": "Expected delivery date.",
    "buyer_employee_id": "Buyer (purchasing) responsible for the PO.",
    "requester_employee_id": "Employee who requested the purchase.",
    "description": "Free-text description.",
    "process_events.description": "Event description as recorded by the source system (German).",
    "material_number": "Material number.",
    "line_number": "Line number within the document.",
    "quantity": "Quantity (3 decimals).",
    "unit": "Unit of measure.",
    "unit_price": "Unit price (2 decimals) in the document currency.",
    "net_amount": "Net amount (excluding VAT), DECIMAL(18,2), in the record's currency.",
    "vat_rate": "VAT rate as a fraction (0.19 = 19 %).",
    "vat_amount": "VAT amount, DECIMAL(18,2), in the record's currency.",
    "gross_amount": "Gross amount (net + VAT), DECIMAL(18,2), in the record's currency.",
    "delivery_note_number": "Supplier delivery note number recorded at goods receipt.",
    "receipt_date": "Date the goods were received.",
    "posting_date": "Posting date in the ERP.",
    "receiving_employee_id": "Warehouse employee who received the goods.",
    "warehouse": "Receiving warehouse.",
    "inspection_status": "Incoming inspection result (passed, passed_with_remarks, partially_rejected).",
    "total_received_quantity": "Total quantity received.",
    "total_accepted_quantity": "Total quantity accepted after inspection.",
    "total_rejected_quantity": "Total quantity rejected after inspection.",
    "received_quantity": "Quantity received on this line.",
    "accepted_quantity": "Quantity accepted on this line.",
    "rejected_quantity": "Quantity rejected on this line.",
    "ordered_quantity": "Quantity of the referenced PO line (from silver.purchase_order_line_items).",
    # --- invoices ---
    "invoice_date": "Invoice date printed by the supplier.",
    "received_date": "Date NordWerk received the invoice.",
    "due_date": "Payment due date according to the payment terms.",
    "po_reference": "PO number printed on the invoice (soft reference: may be empty, wrong or another supplier's PO).",
    "po_line_number": "PO line number the invoice line refers to (empty for unordered lines).",
    "delivery_note_reference": "Delivery note number printed on the invoice.",
    "supplier_name_on_invoice": "Supplier name as printed on the invoice (may differ from the vendor master).",
    "supplier_vat_id_on_invoice": "Supplier VAT ID as printed on the invoice.",
    "supplier_iban_on_invoice": "IBAN printed on the invoice (may be invalid or differ from the vendor master).",
    "payment_terms_text": "Payment terms text as printed.",
    "invoice_format": "Invoice format: xrechnung_xml, zugferd_pdf, pdf or scanned_pdf.",
    "channel": "Channel the invoice arrived through (email, peppol, post, supplier_portal).",
    "support_tickets.channel": "Channel the ticket was raised through.",
    "language": "Document language (de, en).",
    "processing_status": "AP processing status at the snapshot (received ... posted, paid, rejected, on_hold).",
    "approval_status": "Approval status at the snapshot (not_required, pending, approved, rejected, ...).",
    "payment_status": "Payment status at the snapshot (unpaid, scheduled, paid, payment_failed, not_payable).",
    "hold_reason": "Reason the invoice is on hold, if any.",
    "payment_date": "Date the invoice was paid (simulated); empty if unpaid.",
    # --- approvals ---
    "approval_role": "Role in which the approver acted.",
    "step_number": "Sequence number of the approval step for the invoice.",
    "assigned_at": "When the approval step was assigned.",
    "decided_at": "When the approver decided; empty while pending.",
    "outcome": "Approval step outcome: approved, rejected, escalated or pending.",
    "process_events.outcome": "Event outcome: completed, approved, rejected, on_hold or failed.",
    "comments": "Approver comments.",
    "escalation_status": "none, reminder_sent or escalated.",
    "escalated_to_employee_id": "Employee the step was escalated to.",
    # --- payments ---
    "payment_reference": "Payment reference sent to the bank (should be unique).",
    "remittance_information": "Remittance text (invoice number and date).",
    "scheduled_date": "Date the payment was scheduled.",
    "amount": "Amount paid (simulated), DECIMAL(18,2), in the payment currency.",
    "discount_amount": "Cash discount deducted at payment.",
    "method": "Payment method.",
    "iban_used": "IBAN the simulated payment was sent to.",
    "simulated_bank_reference": "Simulated bank transaction reference (no real payment exists).",
    # --- communications ---
    "timestamp": "Event or message time as recorded in the source (ISO 8601 text in CSV).",
    "sent_at": "Time the e-mail was sent (source column 'timestamp').",
    "direction": "inbound, outbound or internal.",
    "sender_name": "Sender display name (fictional).",
    "sender_address": "Sender address (fictional .example domain).",
    "recipient_name": "Recipient display name (fictional).",
    "recipient_address": "Recipient address (fictional .example domain).",
    "subject": "Subject line.",
    "body": "Message body (CRLF normalised to LF in Silver).",
    "related_supplier_id": "Supplier the message/ticket concerns, where recorded by the source system.",
    "related_invoice_id": "Invoice the message/ticket concerns, where recorded by the source system.",
    "attachment_name": "Attachment file name, if any.",
    "created_at": "Ticket creation time.",
    "closed_at": "Ticket closing time; empty while open.",
    "priority": "Ticket priority.",
    "requester_name": "Person who raised the ticket.",
    "resolution": "Resolution text.",
    "assigned_employee_id": "Employee the ticket is assigned to.",
    "resolution_hours": "Hours from ticket creation to closing (NULL while open).",
    # --- process events ---
    "activity": "Recorded activity name (20 values, e.g. 'Invoice received', 'Approval completed').",
    "event_timestamp": "Event time (source column 'timestamp').",
    "exception_category": "Exception category recorded on 'Exception detected' events.",
    "source_system": "System that recorded the event (ERP, E-Invoice Gateway, ...).",
    "case_event_sequence": "Order of the event within its case (by timestamp, then event id).",
    "activity_occurrence": "How many times this activity has occurred in the case up to and including this event.",
    "previous_event_timestamp": "Timestamp of the previous event of the same case (NULL for the first event).",
    "previous_activity": "Activity of the previous event of the same case.",
    "hours_since_previous_event": "Hours since the previous event of the same case (NULL for the first event).",
    "is_manual": "Performed by a named employee (not 'System', not 'Supplier'): manual-work indicator.",
    "is_system": "Performed by the system (role = 'System').",
    "is_repeat_activity": "Activity already occurred earlier in the case (rework/repeat indicator).",
    # --- Silver derived ---
    "expected_net_amount": "round(quantity x unit_price, 2): the arithmetic line net amount.",
    "is_pending": "Approval step has no decision at the snapshot.",
    "elapsed_hours": "Hours from assignment to decision, or to the snapshot end for pending steps.",
    "reference_first_used_by": "Earlier payment that first used this payment reference (duplicates only).",
    "supplier_exists": "Invoice supplier_id matches a registered supplier.",
    "supplier_status": "Status of the supplier (active, inactive, blocked).",
    "supplier_country": "Country of the supplier.",
    "supplier_category": "Category of the supplier.",
    "supplier_currency": "Supplier's default currency.",
    "supplier_name": "Registered legal name of the supplier.",
    "expected_vat_rate": "Expected VAT rate: German supplier 19 % (7 % catering), foreign supplier 0 %.",
    "matched_po_id": "PO whose po_number equals the invoice's po_reference (NULL if none).",
    "po_net_amount": "Net amount of the matched PO.",
    "po_invoiced_net_to_date": "Running net amount invoiced against the PO up to and including this invoice (by receipt order).",
    "po_invoice_sequence": "Position of the invoice among the invoices referencing the same PO (by receipt order).",
    "matched_gr_id": "Goods receipt of the billed delivery (same PO and delivery note), if any.",
    "line_count": "Number of invoice lines.",
    "lines_net_total": "Sum of the invoice line net amounts.",
    "max_price_variance_ratio": "Largest |invoice unit price - PO unit price| / PO unit price over matched lines.",
    "gr_accepted_value": "Accepted goods receipt quantity x PO unit price over matched lines (NULL without GR).",
    "duplicate_of_invoice_id": "Earlier invoice this one duplicates (NULL if not a duplicate candidate).",
    "duplicate_match_rule": "Rule that matched: same_normalized_invoice_number or same_gross_amount_and_invoice_date.",
    "approval_steps": "Number of approval steps recorded for the invoice.",
    "payment_records": "Number of payment records for the invoice (any status).",
    "payments_executed": "Number of executed payments for the invoice.",
    "days_overdue": "Days paid after the due date, or days past due at the snapshot for unpaid invoices; NULL if not overdue.",
    "exception_flag_count": "Number of business-anomaly flags raised for the invoice (flag_partial_delivery excluded).",
    "dq_vat_id_country_mismatch": "VAT ID country prefix differs from the supplier's country.",
    "dq_not_active": "Supplier status is not active.",
    "dq_master_data_incomplete": "Vendor master lacks a VAT ID, IBAN or payment terms, or a BIC for a foreign vendor.",
    "dq_after_snapshot": "Event timestamp is after the data snapshot (technical defect).",
    "dq_closed_before_created": "Ticket closed before it was created (technical defect).",
    "dq_decided_before_assigned": "Approval decided before it was assigned (technical defect).",
    "dq_exception_without_category": "'Exception detected' event without an exception category (technical defect).",
    "dq_outcome_inconsistent": "Pending step with a decision time, or decided step still 'pending' (technical defect).",
    "dq_supplier_differs_from_invoice": "Supplier on this record differs from the invoice's supplier.",
    "process_events.dq_supplier_differs_from_invoice": "Event supplier differs from the invoice supplier.",
    "dq_vat_amount_mismatch": "VAT amount differs from round(net amount x VAT rate, 2).",
    "dq_gross_amount_mismatch": "Gross amount differs from net + VAT.",
    "dq_iban_invalid": "IBAN fails the structure, national length or mod-97 check.",
    "dq_vat_id_format_invalid": "VAT ID does not match its country's format (German IDs incl. check digit).",
    "dq_missing_vat_id": "VAT ID is missing.",
    "dq_quantity_inconsistent": "Received quantity differs from accepted + rejected.",
    "dq_has_rejections": "Rejected quantity is greater than zero.",
    "dq_partial_delivery": "Receipt line delivered less than the PO line quantity (informational).",
    "dq_line_arithmetic_error": "Line amounts do not add up (net = qty x price, VAT = net x rate, gross = net + VAT).",
    # --- Gold: dimensions ---
    "date_key": "Calendar date (primary key of dim_date).",
    "year": "Calendar year.", "quarter": "Calendar quarter (1-4).", "month": "Calendar month (1-12).",
    "year_month": "Year and month as text, YYYY-MM.",
    "month_start": "First day of the month.",
    "month_name": "English month name.",
    "iso_day_of_week": "ISO day of week (1 = Monday ... 7 = Sunday).",
    "iso_week": "ISO week number.",
    "is_weekend": "Saturday or Sunday.",
    "is_in_data_period": "Date lies within the synthetic data period.",
    "master_data_incomplete": "Vendor master record is incomplete (or missing).",
    "employee_name": "First and last name.",
    "department_name": "Department name (English).",
    "department_name_de": "Department name (German).",
    "department_cost_center": "Department cost centre.",
    # --- Gold: fact_invoice ---
    "invoice_month": "First day of the calendar month of the invoice date.",
    "po_department_id": "Department of the matched PO.",
    "goods_receipt_date": "Receipt date of the matched goods receipt.",
    "max_approval_level": "Highest approval level among the invoice's approval steps.",
    "approval_first_assigned_at": "Earliest approval assignment.",
    "approval_last_decided_at": "Latest approval decision.",
    "approval_hours_decided": "Sum of decided approval step durations in hours.",
    "approval_escalations": "Approval steps with escalation_status = escalated.",
    "approval_reminders": "Approval steps with escalation_status = reminder_sent.",
    "approvals_pending": "Approval steps still pending at the snapshot.",
    "amount_paid": "Sum of executed (simulated) payment amounts, in the invoice/payment currency.",
    "discount_taken": "Sum of cash discounts deducted by executed payments.",
    "payments_returned": "Number of payments returned by the (simulated) bank.",
    "days_receipt_to_payment": "Days from received_date to payment_date (NULL if unpaid).",
    "days_paid_after_due": "payment_date - due_date in days; negative = paid early, NULL if unpaid.",
    "is_paid": "payment_status = paid.",
    "is_rejected": "Invoice rejected or not payable.",
    "is_open": "Outstanding at the snapshot: not paid and not rejected / not payable.",
    "is_open_overdue": "Outstanding and due before the snapshot date.",
    "is_paid_late": "Paid after the due date.",
    "is_overdue": "Paid late or open past due at the snapshot (Silver flag_overdue).",
    "outstanding_amount": "Gross amount if outstanding at the snapshot, else 0.",
    "has_exception": "exception_flag_count > 0.",
    "flag_supplier_data_mismatch": "Supplier name, VAT ID or IBAN on the invoice differs from the vendor master.",
    "flag_po_reference_invalid": "PO reference does not exist or belongs to another supplier.",
    # --- Gold: processing times ---
    "received_at": "First 'Invoice received' event.",
    "registered_at": "First 'Invoice registered' event.",
    "first_validated_at": "First 'Invoice validated' event.",
    "validated_at": "Last 'Invoice validated' event (final validation, after any rework).",
    "approval_completed_at": "Last 'Approval completed' event (NULL if no approval).",
    "posted_at": "First 'Invoice posted' event.",
    "payment_completed_at": "First 'Payment completed' event.",
    "first_event_at": "Earliest event.",
    "last_event_at": "Latest event.",
    "event_count": "Number of events.",
    "validation_count": "Number of 'Invoice validated' events.",
    "has_rework": "Invoice validated more than once.",
    "approval_requested": "Case contains an 'Approval requested' event.",
    "is_completed_case": "Case contains a 'Payment completed' event.",
    "receipt_to_registration_hours": "registered_at - received_at, hours.",
    "registration_to_validation_hours": "validated_at - registered_at, hours.",
    "validation_to_approval_hours": "approval_completed_at - validated_at, hours (NULL without approval).",
    "approval_to_posting_hours": "posted_at - approval_completed_at, hours (NULL without approval or posting).",
    "validation_to_posting_hours": "posted_at - validated_at, hours.",
    "posting_to_payment_hours": "payment_completed_at - posted_at, hours.",
    "receipt_to_payment_hours": "payment_completed_at - received_at, hours (completed cases only).",
    "total_observed_hours": "last_event_at - first_event_at, hours.",
    "stage_order": "Display order of the lifecycle stage.",
    "stage": "Lifecycle stage measured (matches the *_hours columns of invoice_processing_times).",
    "invoices_measured": "Invoices with both milestone timestamps of the stage.",
    "invoices_not_measurable": "Invoices missing at least one milestone of the stage (left NULL, not imputed).",
    "avg_hours": "Average duration in hours.", "median_hours": "Median duration in hours.",
    "p90_hours": "90th percentile duration in hours.", "min_hours": "Shortest duration in hours.",
    "max_hours": "Longest duration in hours.",
    # --- Gold: supplier performance ---
    "invoice_count": "Number of invoices.",
    "total_gross_amount": "Sum of gross amounts, in the row's currency.",
    "total_net_amount": "Sum of net amounts, in the row's currency.",
    "avg_gross_amount": "Average gross amount, in the row's currency.",
    "first_invoice_date": "Earliest invoice date.",
    "last_invoice_date": "Latest invoice date.",
    "active_months": "Number of distinct invoice months.",
    "paid_invoice_count": "Invoices with payment_status = paid.",
    "avg_days_receipt_to_payment": "Average days from receipt to payment (paid invoices).",
    "avg_days_paid_after_due": "Average days paid after the due date (negative = early).",
    "paid_late_count": "Invoices paid after the due date.",
    "overdue_invoice_count": "Invoices paid late or open past due (is_overdue).",
    "open_overdue_count": "Outstanding invoices past due at the snapshot.",
    "open_invoice_count": "Outstanding invoices at the snapshot.",
    "exception_invoice_count": "Invoices with at least one exception flag.",
    "exception_rate": "exception_invoice_count / invoice_count.",
    "exception_flags_total": "Sum of exception_flag_count.",
    "duplicate_candidate_count": "Invoices flagged as duplicate candidates.",
    # --- Gold: approvals ---
    "approver_name": "Name of the approver.",
    "approver_department_id": "Department of the approver.",
    "approver_department_name": "Department name of the approver.",
    "assigned_month": "First day of the month the step was assigned.",
    "duration_hours": "decided_at - assigned_at in hours (decided steps only).",
    "open_age_hours": "Snapshot end - assigned_at in hours (pending steps only).",
    "sla_hours": "Approval SLA in hours (approval_sla_days x 24; default 5 days).",
    "is_delayed": "Step open longer than the SLA (decided late or still pending past the SLA).",
    "approval_steps_total": "Number of approval steps.",
    "decided_steps": "Steps with a decision.", "pending_steps": "Steps pending at the snapshot.",
    "delayed_steps": "Steps exceeding the SLA.", "delayed_rate": "delayed_steps / approval_steps.",
    "approved_steps": "Steps with outcome approved.", "rejected_steps": "Steps with outcome rejected.",
    "escalated_steps": "Steps with outcome escalated.", "reminder_steps": "Steps for which a reminder was sent.",
    "avg_duration_hours": "Average decided step duration, hours.",
    "median_duration_hours": "Median decided step duration, hours.",
    "p90_duration_hours": "90th percentile decided step duration, hours.",
    "max_duration_hours": "Longest decided step duration, hours.",
    "max_open_age_hours": "Oldest pending step age at the snapshot, hours.",
    "approval_summary.approval_steps": "Number of approval steps in the group.",
    "fact_invoice.approval_steps": "Number of approval steps for the invoice.",
    # --- Gold: exceptions ---
    "exception_source": "silver_validation (Silver flag), process_event (recorded exception category) or invoice_hold.",
    "exception_type": "Exception type: Silver flag name without 'flag_', event exception category or hold reason.",
    "supplier_count": "Distinct suppliers affected.",
    "affected_gross_amount": "Sum of gross amounts of affected invoices, in the row's currency.",
    "share_of_currency_invoices": "Affected invoices / all invoices in the same currency.",
    "first_month": "First invoice month with this exception.",
    "last_month": "Last invoice month with this exception.",
    # --- Gold: activities ---
    "events_per_invoice": "event_count / invoice_count.",
    "share_of_invoices": "Invoices with the activity / all invoices.",
    "repeat_event_count": "Events that repeat an activity already seen in the case.",
    "invoices_with_repeat": "Invoices in which the activity repeats.",
    "outcome_completed": "Events with outcome completed.", "outcome_approved": "Events with outcome approved.",
    "outcome_rejected": "Events with outcome rejected.", "outcome_on_hold": "Events with outcome on_hold.",
    "outcome_failed": "Events with outcome failed.",
    "manual_event_count": "Events performed by a named employee.",
    "system_event_count": "Events performed by the system.",
    "supplier_event_count": "Events performed by the supplier.",
    "department_count": "Distinct departments recording the activity.",
    "avg_hours_since_previous_event": "Average hours since the previous event of the same case.",
    "median_hours_since_previous_event": "Median hours since the previous event of the same case.",
    "event_month": "First day of the calendar month of the event.",
    # --- Gold: automation inputs ---
    "avg_events_per_month": "event_count / months_observed.",
    "months_observed": "Distinct calendar months with events.",
    "manual_share": "manual_event_count / event_count.",
    "system_share": "System events / event_count.",
    "avg_wait_hours_before": "Average hours between the previous event and this activity.",
    "median_wait_hours_before": "Median hours between the previous event and this activity.",
    "repeat_share": "repeat_event_count / event_count.",
    "exception_event_count": "Events with outcome failed/on_hold/rejected or an exception category.",
    "exception_event_share": "exception_event_count / event_count.",
    "email_count": "E-mails linked to the supplier by the source system.",
    "inbound_email_count": "Inbound e-mails linked to the supplier.",
    "support_ticket_count": "Support tickets linked to the supplier.",
    "supplier_contacted_events": "'Supplier contacted' events in the supplier's cases.",
    "invoice_corrected_events": "'Invoice corrected' events in the supplier's cases.",
    "metric_group": "Metric group (volume, manual_work, duration, rework, exceptions, approvals, supplier_contact).",
    "metric": "Metric name.",
    "value": "Metric / KPI value (see unit and definition).",
    "unit": "Unit of the value (currency code for monetary KPIs).",
    "purchase_order_line_items.unit": "Unit of measure.",
    "invoice_line_items.unit": "Unit of measure.",
    "goods_receipt_line_items.unit": "Unit of measure.",
    "definition": "Exact calculation of the metric / KPI.",
    # --- Gold: finance ---
    "paid_gross_amount": "Gross amount of invoices paid by the snapshot.",
    "outstanding_invoice_count": "Invoices outstanding at the snapshot.",
    "outstanding_gross_amount": "Gross amount outstanding at the snapshot.",
    "overdue_open_invoice_count": "Outstanding invoices past due at the snapshot.",
    "overdue_open_gross_amount": "Gross amount of outstanding invoices past due at the snapshot.",
    "rejected_invoice_count": "Rejected / not payable invoices.",
    "rejected_gross_amount": "Gross amount of rejected / not payable invoices.",
    "paid_on_time_count": "Paid invoices with payment_date <= due_date.",
    "on_time_payment_rate": "paid_on_time_count / paid_invoice_count.",
    "payment_month": "First day of the month of the payment date.",
    "payment_count": "Executed payments.",
    "payment_runs": "Distinct payment runs.",
    # --- Gold: KPIs ---
    "kpi_id": "KPI identifier.", "kpi_group": "KPI group.", "kpi_name": "KPI display name.",
    "dimension": "Breakdown dimension (NULL for totals).", "dimension_value": "Value of the breakdown dimension.",
    "as_of_date": "Snapshot date the status-dependent KPIs refer to.",
}

_FLAG_DOCS = {flag: desc for _, flag, _, _, desc in _BUSINESS_FLAGS}
_FLAG_DOCS.update({
    "flag_vat_amount_mismatch": DESCRIPTIONS["dq_vat_amount_mismatch"],
    "flag_gross_amount_mismatch": DESCRIPTIONS["dq_gross_amount_mismatch"],
    "flag_po_reference_missing": "Invoice has no PO reference.",
    "flag_vat_id_missing": "Invoice shows no supplier VAT ID.",
    "flag_vat_id_format_invalid": "Supplier VAT ID on the invoice does not match its country's format.",
    "flag_iban_invalid": "IBAN on the invoice fails the length or mod-97 check.",
    "flag_due_before_invoice_date": "Due date is before the invoice date.",
    "flag_payment_amount_mismatch": "An executed payment's amount + discount differs from the invoice gross amount.",
    "flag_duplicate_payment_reference": "A payment for the invoice reuses an earlier payment reference.",
    "flag_payment_returned": "A payment for the invoice was returned by the (simulated) bank.",
})

LAYER_TEXT = {
    "bronze": ("Bronze", "Source records exactly as delivered (CSV: every column VARCHAR; Parquet: stored types), "
                         "plus lineage columns. No trimming, casting or correction."),
    "silver": ("Silver", "Typed, standardised and validated records, one row per Bronze record, with dq_*/flag_* "
                         "quality indicators. Anomalies are flagged, never corrected or removed."),
    "gold": ("Gold", "Business-ready analytical datasets built only by the SQL files in sql/gold/."),
}


def describe(table: str, column: str) -> str | None:
    return DESCRIPTIONS.get(f"{table}.{column}") or DESCRIPTIONS.get(column) or _FLAG_DOCS.get(column) or (
        _FLAG_DOCS.get("flag_" + column[3:]) if column.startswith("dq_") else None)


def _balanced(expr: str) -> bool:
    return expr.count("(") == expr.count(")") and expr.count("'") % 2 == 0


def _silver_expressions(sql_dir: Path) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Complete single-line '<expr> AS <column>' expressions per Silver table, and each table's SQL file."""
    out: dict[str, dict[str, str]] = {}
    files: dict[str, str] = {}
    for path in sorted(sql_dir.glob("*.sql")):
        for block in re.split(r"(?=CREATE OR REPLACE TABLE)", path.read_text(encoding="utf-8")):
            m = re.match(r"CREATE OR REPLACE TABLE silver\.(\w+)", block)
            if not m:
                continue
            files[m.group(1)] = path.name
            exprs = out.setdefault(m.group(1), {})
            for line in block.splitlines():
                hit = re.match(r"^\s*(?!--)(.+?)\s+AS\s+(\w+),?\s*$", line)
                if not hit:
                    continue
                expr = re.sub(r"\s+", " ", hit.group(1)).strip()
                if (expr and _balanced(expr)
                        and not expr.upper().startswith(("SELECT", "WITH", "FROM", "CREATE", "ROWS", "WHEN"))):
                    exprs.setdefault(hit.group(2), expr)
    return out, files


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def generate_data_dictionary(db: Database, sql_dir: Path, manifest_path: Path) -> str:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    contract = {t: {c["name"]: c for c in spec["schema"]} for t, spec in manifest["tables"].items()}
    gold = {d.name: d for d in parse_gold_datasets(sql_dir / "gold")}
    silver_expr, silver_files = _silver_expressions(sql_dir / "silver")
    missing: list[str] = []
    lines = [
        "# TransmutIQ data dictionary (Stage 2)",
        "",
        "> Generated by `python scripts/generate_data_dictionary.py` from the built DuckDB warehouse and the",
        "> Stage 1 source contract (`data/raw/manifest.json`). Do not edit by hand: a test fails when this file",
        "> differs from the generated output. All data describes the fictional NordWerk GmbH and is synthetic.",
        "",
        "Conventions: monetary columns are `DECIMAL(18,2)` in the currency of the row's `currency` column and",
        "are never summed across currencies; `*_hours` are decimal hours; rates and shares are ratios (0-1);",
        "status values are as of the snapshot date. **Nullable** shows the Stage 1 contract for source columns",
        "(`yes`/`no`) and, for derived columns, whether nulls occur in the reference build (`observed: yes/no`).",
        "Ground-truth labels are not part of any layer.",
        "",
        "## Contents",
        "",
    ]
    def tables_of(schema: str) -> list[str]:
        # Stage 2 scope: Gold tables declared in sql/gold (Stage 3 tables are documented in
        # docs/architecture/STAGE_3_PROCESS_DISCOVERY.md and the Stage 3 export manifest).
        names = db.list_tables(schema)
        return [t for t in names if t in gold] if schema == "gold" else names

    for schema in ("bronze", "silver", "gold"):
        tables = tables_of(schema)
        lines.append(f"* **{LAYER_TEXT[schema][0]}** ({len(tables)} tables): "
                     + ", ".join(f"[{schema}.{t}](#{schema}{t.replace('_', '')})" for t in tables))
    lines.append("")
    for schema in ("bronze", "silver", "gold"):
        title, text = LAYER_TEXT[schema]
        lines += [f"## {title} layer", "", text, ""]
        for table in tables_of(schema):
            source_table = table if table in contract else None
            if schema == "bronze":
                source = f"`data/raw/{table}/{table}.csv` (or `.parquet`)"
                purpose = f"Landed copy of the Stage 1 operational table `{table}`."
                grain = "one row per source record"
            elif schema == "silver":
                source = f"`bronze.{table}`" if source_table else "Silver entity tables (see SQL)"
                purpose = ("Standardised and validated " + table.replace("_", " ") + "."
                           if source_table else "Cross-table validation of every invoice (business-anomaly flags).")
                grain = (f"one row per {PRIMARY_KEYS[table]}" if table in PRIMARY_KEYS else "one row per invoice_id")
            else:
                ds = gold[table]
                source = ", ".join(f"`{s}`" for s in ds.source_tables) or "—"
                purpose, grain = ds.description, ds.grain
            sql_file = {"bronze": "built by `transmutiq.data_platform.bronze` (no SQL file)",
                        "silver": f"`sql/silver/{silver_files.get(table, '')}`",
                        "gold": f"`sql/gold/{gold[table].sql_file.name}`" if schema == "gold" else ""}[schema]
            lines += [
                f"### {schema}.{table}",
                "",
                f"* Dataset: `{table}` · Layer: {title} · Table: `{schema}.{table}`",
                f"* Purpose: {purpose}",
                f"* Grain: {grain}",
                f"* Source dataset(s): {source}",
                f"* Transformation: {sql_file}",
                "",
                "| Column | Type | Nullable | Description / business definition | Transformation |",
                "|---|---|---|---|---|",
            ]
            for column, dtype in db.columns(schema, table):
                desc = describe(table, column)
                if desc is None:
                    missing.append(f"{schema}.{table}.{column}")
                    desc = "UNDOCUMENTED"
                spec = contract.get(table, {}).get("timestamp" if column in ("sent_at", "event_timestamp")
                                                   else column)
                if spec is not None and not column.startswith("_"):
                    nullable = "yes" if spec["nullable"] else "no"
                else:
                    has_null = db.scalar(f'SELECT count(*) > 0 FROM {schema}."{table}" WHERE "{column}" IS NULL')
                    nullable = f"observed: {'yes' if has_null else 'no'}"
                if schema == "bronze":
                    transform = "lineage (added at ingestion)" if column.startswith("_") else "none (as delivered)"
                elif schema == "silver":
                    expr = silver_expr.get(table, {}).get(column)
                    transform = f"`{_md(expr)}`" if expr else f"see `sql/silver/{silver_files.get(table, '')}`"
                else:
                    transform = f"see `sql/gold/{gold[table].sql_file.name}`"
                lines.append(f"| `{column}` | {dtype} | {nullable} | {_md(desc)} | {transform} |")
            lines.append("")
    if missing:
        raise ValueError(f"undocumented columns: {missing}")
    return "\n".join(lines).rstrip() + "\n"


def write_data_dictionary(db_path: Path, sql_dir: Path, manifest_path: Path, output: Path) -> Path:
    with open_database(db_path, read_only=True) as db:
        text = generate_data_dictionary(db, sql_dir, manifest_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    return output
