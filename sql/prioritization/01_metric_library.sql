-- =============================================================================
-- Stage 4 Gold: measured metric library for automation-opportunity scoring.
--
-- Every row is a fact counted from the Stage 2 warehouse (silver.*, gold.*) or the
-- Stage 3 discovery outputs (gold.process_*). Nothing here is estimated: handling
-- minutes, automation shares and costs are assumptions held in the Stage 4
-- configuration (transmutiq.prioritization.catalogue) and published separately in
-- gold.automation_scoring_assumptions. Ground-truth labels are never read.
--
-- Conventions
--   *_per_month   count / months_observed (distinct months with recorded process events)
--   *_rate        affected invoices / all invoices (common denominator, so rates compare)
--   *_share       numerator / denominator as stated in the definition
-- Exception types are grouped into opportunity scopes by the `exception_group` mapping
-- below (Silver validation flags, process-event exception categories and invoice holds).
-- =============================================================================

-- dataset: gold.automation_metric_library
-- description: Measured operational metrics (volumes, manual touches, error, rework, standardisation and exception-mix shares) that the Stage 4 opportunity catalogue references by key.
-- grain: one row per metric_key
CREATE OR REPLACE TABLE gold.automation_metric_library AS
WITH months AS (
    SELECT CAST(count(DISTINCT date_trunc('month', event_timestamp)) AS DOUBLE) AS n FROM silver.process_events
),
inv AS (SELECT CAST(count(*) AS DOUBLE) AS n FROM gold.fact_invoice),
exception_group(exception_type, exception_group) AS (
    VALUES
        ('line_arithmetic_error', 'capture'), ('line_total_mismatch', 'capture'),
        ('data_entry_error', 'capture'), ('calculation_error', 'capture'),
        ('duplicate_candidate', 'duplicate'), ('duplicate_payment_reference', 'duplicate'),
        ('duplicate_suspected', 'duplicate'),
        ('po_reference_missing', 'po_matching'), ('po_not_found', 'po_matching'),
        ('po_supplier_mismatch', 'po_matching'), ('price_variance', 'po_matching'),
        ('line_without_po_line', 'po_matching'), ('po_overbilled', 'po_matching'),
        ('missing_po', 'po_matching'), ('po_reference_invalid', 'po_matching'),
        ('goods_receipt_missing', 'gr_matching'), ('quantity_exceeds_accepted', 'gr_matching'),
        ('missing_goods_receipt', 'gr_matching'), ('quantity_variance', 'gr_matching'),
        ('vat_rate_unexpected', 'vat'), ('vat_amount_mismatch', 'vat'), ('vat_id_mismatch', 'vat'),
        ('vat_issue', 'vat'),
        ('supplier_master_incomplete', 'supplier_data'), ('supplier_name_mismatch', 'supplier_data'),
        ('iban_invalid', 'supplier_data'), ('iban_mismatch_master', 'supplier_data'),
        ('bank_details_issue', 'supplier_data'), ('supplier_data_mismatch', 'supplier_data'),
        ('approval_sla_breached', 'approval'),
        ('overdue', 'payment'), ('payment_amount_mismatch', 'payment'), ('payment_returned', 'payment'),
        ('clarification_needed', 'other')
),
exc AS (
    SELECT e.invoice_id, e.exception_source, coalesce(g.exception_group, 'other') AS exception_group
    FROM gold.invoice_exceptions e LEFT JOIN exception_group g USING (exception_type)
),
-- invoices whose import failed (Stage 3 extracted event) count as capture errors
capture_extra AS (
    SELECT DISTINCT invoice_id FROM gold.process_event_log
    WHERE activity = 'E-invoice import error reported' AND invoice_id IS NOT NULL
),
grp_invoices AS (
    SELECT exception_group, invoice_id FROM exc
    UNION SELECT 'capture', invoice_id FROM capture_extra
),
grp_rate AS (
    SELECT exception_group, CAST(count(DISTINCT invoice_id) AS DOUBLE) AS invoices FROM grp_invoices GROUP BY 1
),
-- mix of exceptions that AP actually handled (process-event exception categories) -> exception-pool shares
handled AS (
    SELECT exception_group, CAST(count(*) AS DOUBLE) AS n FROM exc WHERE exception_source = 'process_event' GROUP BY 1
),
handled_total AS (SELECT sum(n) AS n FROM handled),
-- rework: invoices with a repeated validation (Stage 3, sequential approval levels excluded)
rework_cases AS (
    SELECT DISTINCT invoice_id FROM gold.process_event_log
    WHERE is_repeat_activity AND activity = 'Invoice validated' AND invoice_id IS NOT NULL
),
grp_rework AS (
    SELECT g.exception_group, CAST(count(DISTINCT g.invoice_id) AS DOUBLE) AS invoices
    FROM grp_invoices g JOIN rework_cases r USING (invoice_id) GROUP BY 1
),
capture_rework AS (
    SELECT CAST(count(DISTINCT invoice_id) AS DOUBLE) AS invoices FROM (
        SELECT invoice_id FROM gold.process_event_log
        WHERE is_repeat_activity AND activity = 'Invoice registered' AND invoice_id IS NOT NULL
        UNION SELECT g.invoice_id FROM grp_invoices g JOIN rework_cases r USING (invoice_id)
        WHERE g.exception_group = 'capture'
    )
),
clarification_loops AS (
    SELECT CAST(count(DISTINCT invoice_id) AS DOUBLE) AS invoices FROM gold.process_event_log
    WHERE activity = 'Invoice validated' AND previous_activity = 'Clarification received' AND invoice_id IS NOT NULL
),
-- recorded manual touches (performed by a named employee) per activity
manual AS (
    SELECT activity, CAST(count(CASE WHEN is_manual THEN 1 END) AS DOUBLE) AS manual_events,
           CAST(count(*) AS DOUBLE) AS events
    FROM silver.process_events GROUP BY activity
),
fi AS (
    SELECT CAST(count(*) AS DOUBLE) AS invoices,
           CAST(count(CASE WHEN invoice_format IN ('xrechnung_xml', 'zugferd_pdf', 'pdf') THEN 1 END) AS DOUBLE) AS machine_readable,
           CAST(count(CASE WHEN invoice_format IN ('xrechnung_xml', 'zugferd_pdf') THEN 1 END) AS DOUBLE) AS structured,
           CAST(count(CASE WHEN approval_steps > 0 THEN 1 END) AS DOUBLE) AS approval_invoices
    FROM gold.fact_invoice
),
iv AS (
    SELECT CAST(count(CASE WHEN invoice_number IS NOT NULL AND supplier_id IS NOT NULL AND gross_amount IS NOT NULL
                            THEN 1 END) AS DOUBLE) AS dup_checkable,
           CAST(count(matched_po_id) AS DOUBLE) AS po_invoices,
           CAST(count(CASE WHEN po_type = 'goods' THEN 1 END) AS DOUBLE) AS goods_invoices,
           CAST(count(CASE WHEN po_type = 'goods' AND matched_gr_id IS NOT NULL THEN 1 END) AS DOUBLE) AS goods_with_gr,
           CAST(count(CASE WHEN supplier_country = 'DE' THEN 1 END) AS DOUBLE) AS domestic
    FROM silver.invoice_validation
),
-- supplier correspondence (excludes invoice submissions, payment-status e-mails and internal mail)
corr AS (
    SELECT CAST(count(*) AS DOUBLE) AS emails,
           CAST(count(CASE WHEN category <> 'general_clarification' THEN 1 END) AS DOUBLE) AS categorised
    FROM silver.emails
    WHERE direction IN ('inbound', 'outbound')
      AND category IN ('amount_discrepancy', 'missing_po_clarification', 'general_clarification',
                       'master_data_update', 'bank_details_query', 'vat_discrepancy',
                       'duplicate_invoice_notification')
),
-- status inquiries raised by suppliers or staff (inbound e-mails and service-desk tickets)
inq AS (
    SELECT 'email' AS channel, email_id AS id, related_invoice_id AS invoice_id FROM silver.emails
    WHERE direction = 'inbound' AND category IN ('payment_status_enquiry', 'overdue_payment_enquiry')
    UNION ALL
    SELECT 'ticket', ticket_id, related_invoice_id FROM silver.support_tickets
    WHERE category IN ('payment_status', 'blocked_invoice')
),
inq_stats AS (
    SELECT CAST(count(*) AS DOUBLE) AS inquiries,
           CAST(count(invoice_id) AS DOUBLE) AS linked,
           CAST(count(DISTINCT invoice_id) AS DOUBLE) AS invoices_asked
    FROM inq
),
inq_repeat AS (
    SELECT CAST(count(*) AS DOUBLE) AS invoices FROM (
        SELECT invoice_id FROM inq WHERE invoice_id IS NOT NULL GROUP BY invoice_id HAVING count(*) > 1)
),
approval_chase AS (
    SELECT CAST(count(DISTINCT invoice_id) AS DOUBLE) AS invoices FROM silver.process_events
    WHERE activity IN ('Approval reminder sent', 'Approval escalated')
),
approval_admin AS (
    SELECT (SELECT CAST(count(*) AS DOUBLE) FROM silver.emails WHERE category = 'approval_reminder')
         + (SELECT CAST(count(*) AS DOUBLE) FROM silver.support_tickets WHERE category = 'approval_workflow') AS items
),
exception_manual AS (
    SELECT sum(manual_events) AS n FROM manual
    WHERE activity IN ('Exception detected', 'Invoice corrected', 'Internal clarification requested')
),
rows AS (
    -- volumes ------------------------------------------------------------------------------------
    SELECT 'months_observed' AS metric_key, 'period' AS metric_group, months.n AS value, 'months' AS unit,
           months.n AS numerator, NULL::DOUBLE AS denominator, 'silver.process_events' AS source_tables,
           'Distinct calendar months with recorded process events' AS definition FROM months
    UNION ALL SELECT 'invoices_per_month', 'volume', fi.invoices / months.n, 'invoices/month', fi.invoices, months.n,
           'gold.fact_invoice', 'Invoices received per month' FROM fi, months
    UNION ALL SELECT 'po_invoices_per_month', 'volume', iv.po_invoices / months.n, 'invoices/month', iv.po_invoices, months.n,
           'silver.invoice_validation', 'Invoices matched to a purchase order per month' FROM iv, months
    UNION ALL SELECT 'goods_po_invoices_per_month', 'volume', iv.goods_invoices / months.n, 'invoices/month', iv.goods_invoices, months.n,
           'silver.invoice_validation', 'Invoices against goods purchase orders (goods receipt required) per month' FROM iv, months
    UNION ALL SELECT 'approval_invoices_per_month', 'volume', fi.approval_invoices / months.n, 'invoices/month', fi.approval_invoices, months.n,
           'gold.fact_invoice', 'Invoices with at least one approval step per month' FROM fi, months
    UNION ALL SELECT 'supplier_correspondence_emails_per_month', 'volume', corr.emails / months.n, 'e-mails/month', corr.emails, months.n,
           'silver.emails', 'Inbound and outbound supplier clarification e-mails per month (no invoice submissions, status enquiries or internal mail)' FROM corr, months
    UNION ALL SELECT 'status_inquiries_per_month', 'volume', inq_stats.inquiries / months.n, 'inquiries/month', inq_stats.inquiries, months.n,
           'silver.emails, silver.support_tickets', 'Inbound payment-status / overdue enquiries plus payment-status and blocked-invoice tickets per month' FROM inq_stats, months
    UNION ALL SELECT 'approval_admin_items_per_month', 'volume', approval_admin.items / months.n, 'items/month', approval_admin.items, months.n,
           'silver.emails, silver.support_tickets', 'Approval reminder e-mails plus approval-workflow tickets per month' FROM approval_admin, months
    -- manual touches -------------------------------------------------------------------------------
    UNION ALL SELECT 'manual_registration_events_per_month', 'manual_touches', m.manual_events / months.n, 'events/month', m.manual_events, months.n,
           'silver.process_events', 'Manual Invoice registered events per month' FROM manual m, months WHERE m.activity = 'Invoice registered'
    UNION ALL SELECT 'manual_supplier_identification_events_per_month', 'manual_touches', m.manual_events / months.n, 'events/month', m.manual_events, months.n,
           'silver.process_events', 'Manual Supplier identified events per month' FROM manual m, months WHERE m.activity = 'Supplier identified'
    UNION ALL SELECT 'manual_validation_events_per_month', 'manual_touches', m.manual_events / months.n, 'events/month', m.manual_events, months.n,
           'silver.process_events', 'Manual Invoice validated events per month (including repeated validations)' FROM manual m, months WHERE m.activity = 'Invoice validated'
    UNION ALL SELECT 'manual_po_matching_events_per_month', 'manual_touches', m.manual_events / months.n, 'events/month', m.manual_events, months.n,
           'silver.process_events', 'Manual PO matched events per month' FROM manual m, months WHERE m.activity = 'PO matched'
    UNION ALL SELECT 'manual_gr_matching_events_per_month', 'manual_touches', m.manual_events / months.n, 'events/month', m.manual_events, months.n,
           'silver.process_events', 'Manual Goods receipt matched events per month' FROM manual m, months WHERE m.activity = 'Goods receipt matched'
    UNION ALL SELECT 'manual_exception_events_per_month', 'manual_touches', exception_manual.n / months.n, 'events/month', exception_manual.n, months.n,
           'silver.process_events', 'Manual Exception detected, Invoice corrected and Internal clarification requested events per month' FROM exception_manual, months
    UNION ALL SELECT 'manual_approval_request_share', 'manual_touches', m.manual_events / m.events, 'ratio', m.manual_events, m.events,
           'silver.process_events', 'Approval requested events performed manually / all Approval requested events (routing already system-driven when 0)' FROM manual m WHERE m.activity = 'Approval requested'
    -- error rates (share of all invoices with at least one detected exception in the scope) --------------
    UNION ALL SELECT 'error_rate_' || g.grp, 'error_rate', coalesce(r.invoices, 0) / inv.n, 'ratio', coalesce(r.invoices, 0), inv.n,
           'gold.invoice_exceptions, gold.process_event_log',
           'Invoices with at least one ' || g.grp || ' exception (Silver flag, process-event exception or hold) / all invoices'
           || CASE WHEN g.grp = 'capture' THEN '; includes reported e-invoice import errors' ELSE '' END
    FROM (VALUES ('capture'), ('duplicate'), ('po_matching'), ('gr_matching'), ('vat'), ('supplier_data'), ('approval'), ('payment')) g(grp)
    CROSS JOIN inv LEFT JOIN grp_rate r ON r.exception_group = g.grp
    UNION ALL SELECT 'error_rate_approval_within_scope', 'error_rate', coalesce(r.invoices, 0) / fi.approval_invoices, 'ratio',
           coalesce(r.invoices, 0), fi.approval_invoices, 'gold.invoice_exceptions, gold.fact_invoice',
           'Invoices with an approval SLA breach / invoices requiring approval'
    FROM fi LEFT JOIN grp_rate r ON r.exception_group = 'approval'
    -- rework rates -----------------------------------------------------------------------------------
    UNION ALL SELECT 'rework_rate_' || g.grp, 'rework_rate', coalesce(r.invoices, 0) / inv.n, 'ratio', coalesce(r.invoices, 0), inv.n,
           'gold.process_event_log, gold.invoice_exceptions',
           'Invoices with a repeated validation and a ' || g.grp || ' exception / all invoices'
    FROM (VALUES ('duplicate'), ('po_matching'), ('gr_matching'), ('vat')) g(grp)
    CROSS JOIN inv LEFT JOIN grp_rework r ON r.exception_group = g.grp
    UNION ALL SELECT 'rework_rate_capture', 'rework_rate', capture_rework.invoices / inv.n, 'ratio', capture_rework.invoices, inv.n,
           'gold.process_event_log, gold.invoice_exceptions', 'Invoices registered more than once, or validated more than once with a capture exception / all invoices' FROM capture_rework, inv
    UNION ALL SELECT 'rework_rate_supplier_clarification', 'rework_rate', clarification_loops.invoices / inv.n, 'ratio', clarification_loops.invoices, inv.n,
           'gold.process_event_log', 'Invoices with a Clarification received -> Invoice validated loop / all invoices' FROM clarification_loops, inv
    UNION ALL SELECT 'rework_rate_repeat_status_inquiry', 'rework_rate', inq_repeat.invoices / inv.n, 'ratio', inq_repeat.invoices, inv.n,
           'silver.emails, silver.support_tickets', 'Invoices with more than one status inquiry / all invoices' FROM inq_repeat, inv
    UNION ALL SELECT 'rework_rate_approval_chasing', 'rework_rate', approval_chase.invoices / inv.n, 'ratio', approval_chase.invoices, inv.n,
           'silver.process_events', 'Invoices with an approval reminder or escalation / all invoices' FROM approval_chase, inv
    -- standardisation proxies ----------------------------------------------------------------------------
    UNION ALL SELECT 'standardization_machine_readable_share', 'standardization', fi.machine_readable / fi.invoices, 'ratio', fi.machine_readable, fi.invoices,
           'gold.fact_invoice', 'Invoices received as XRechnung, ZUGFeRD or text PDF (not scanned) / all invoices' FROM fi
    UNION ALL SELECT 'structured_einvoice_share', 'standardization', fi.structured / fi.invoices, 'ratio', fi.structured, fi.invoices,
           'gold.fact_invoice', 'Invoices received as XRechnung or ZUGFeRD / all invoices (context)' FROM fi
    UNION ALL SELECT 'standardization_duplicate_key_complete_share', 'standardization', iv.dup_checkable / fi.invoices, 'ratio', iv.dup_checkable, fi.invoices,
           'silver.invoice_validation', 'Invoices with invoice number, supplier and gross amount present (rule-checkable) / all invoices' FROM iv, fi
    UNION ALL SELECT 'standardization_po_reference_share', 'standardization', iv.po_invoices / fi.invoices, 'ratio', iv.po_invoices, fi.invoices,
           'silver.invoice_validation', 'Invoices matched to a purchase order / all invoices' FROM iv, fi
    UNION ALL SELECT 'standardization_goods_receipt_available_share', 'standardization', iv.goods_with_gr / nullif(iv.goods_invoices, 0), 'ratio', iv.goods_with_gr, iv.goods_invoices,
           'silver.invoice_validation', 'Goods-PO invoices with a matched goods receipt / goods-PO invoices' FROM iv
    UNION ALL SELECT 'standardization_domestic_vat_share', 'standardization', iv.domestic / fi.invoices, 'ratio', iv.domestic, fi.invoices,
           'silver.invoice_validation', 'Invoices from German suppliers (domestic VAT rules) / all invoices' FROM iv, fi
    UNION ALL SELECT 'standardization_categorised_correspondence_share', 'standardization', corr.categorised / nullif(corr.emails, 0), 'ratio', corr.categorised, corr.emails,
           'silver.emails', 'Supplier clarification e-mails in a recurring, specific category (not general clarification) / all such e-mails' FROM corr
    UNION ALL SELECT 'standardization_invoice_linked_inquiry_share', 'standardization', inq_stats.linked / nullif(inq_stats.inquiries, 0), 'ratio', inq_stats.linked, inq_stats.inquiries,
           'silver.emails, silver.support_tickets', 'Status inquiries linked to a specific invoice (answerable by lookup) / all status inquiries' FROM inq_stats
    UNION ALL SELECT 'standardization_standard_approval_path_share', 'standardization', 1 - approval_chase.invoices / fi.approval_invoices, 'ratio',
           fi.approval_invoices - approval_chase.invoices, fi.approval_invoices,
           'silver.process_events, gold.fact_invoice', 'Invoices requiring approval that needed no reminder or escalation / invoices requiring approval' FROM approval_chase, fi
    -- risk exposure (context only: never part of hours, savings or ROI) ---------------------------------
    UNION ALL SELECT 'exposure_eur_' || g.grp, 'risk_exposure', coalesce(x.amount, 0), 'EUR', coalesce(x.invoices, 0), NULL::DOUBLE,
           'gold.invoice_exceptions, gold.fact_invoice',
           'Gross amount of EUR invoices with at least one ' || g.grp || ' exception (exposure, not a saving)'
    FROM (VALUES ('duplicate'), ('po_matching'), ('gr_matching'), ('vat'), ('capture')) g(grp)
    LEFT JOIN (SELECT gi.exception_group, CAST(sum(f.gross_amount) AS DOUBLE) AS amount,
                      CAST(count(*) AS DOUBLE) AS invoices
               FROM (SELECT DISTINCT exception_group, invoice_id FROM grp_invoices) gi
               JOIN gold.fact_invoice f USING (invoice_id) WHERE f.currency = 'EUR' GROUP BY 1) x
           ON x.exception_group = g.grp
    -- exception-handling mix (shares of handled process-event exceptions; sum to 1) ----------------------
    UNION ALL SELECT 'exception_mix_' || g.grp, 'exception_mix', coalesce(h.n, 0) / nullif(handled_total.n, 0), 'ratio', coalesce(h.n, 0), handled_total.n,
           'gold.invoice_exceptions', 'Process-event exceptions in the ' || g.grp || ' group / all process-event exceptions handled by AP'
    FROM (VALUES ('capture'), ('duplicate'), ('po_matching'), ('gr_matching'), ('vat'), ('supplier_data'), ('approval'), ('payment'), ('other')) g(grp)
    CROSS JOIN handled_total LEFT JOIN handled h ON h.exception_group = g.grp
)
SELECT metric_key, metric_group, round(value, 6) AS value, unit, numerator, denominator, source_tables, definition,
       'measured' AS evidence_type
FROM rows;
