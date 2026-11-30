"""Default Stage 4 configuration: opportunity catalogue, effort pools, weights and assumptions.

Measured evidence is referenced by metric key (``gold.automation_metric_library``) or by
Stage 3 bottleneck item (``gold.process_bottlenecks.item``); this module never contains a
measured number. Every number below is an **assumption** (handling minutes, assumed pool
shares, automation shares, feasibility, complexity, costs, labour cost, scenario
multipliers). They are illustrative planning values for the fictional NordWerk GmbH, not
vendor quotes or payroll data, and are published with their basis in
``gold.automation_scoring_assumptions``. Change them by passing a JSON configuration
(``--config``); ``--write-default-config`` writes this catalogue as an editable JSON file.
"""

from __future__ import annotations

from transmutiq.prioritization.config import (
    Dimension,
    EffortPool,
    FinancialAssumptions,
    NormalizationRule,
    Opportunity,
    PoolClaim,
    PrioritizationConfig,
    Scenario,
    ScoringWeights,
)

D = Dimension

DEFAULT_WEIGHTS: dict[Dimension, float] = {
    D.TRANSACTION_VOLUME: 15.0,
    D.MANUAL_PROCESSING_TIME: 20.0,
    D.ERROR_RATE: 10.0,
    D.REWORK_RATE: 10.0,
    D.BOTTLENECK_SEVERITY: 10.0,
    D.STANDARDIZATION: 10.0,
    D.AUTOMATION_FEASIBILITY: 10.0,
    D.IMPLEMENTATION_COMPLEXITY: 7.5,
    D.IMPLEMENTATION_COST: 7.5,
}

DEFAULT_NORMALIZATION: dict[Dimension, NormalizationRule] = {
    D.TRANSACTION_VOLUME: NormalizationRule(method="minmax_log"),
    D.MANUAL_PROCESSING_TIME: NormalizationRule(method="minmax"),
    D.ERROR_RATE: NormalizationRule(method="minmax"),
    D.REWORK_RATE: NormalizationRule(method="minmax"),
    D.BOTTLENECK_SEVERITY: NormalizationRule(method="minmax"),
    D.STANDARDIZATION: NormalizationRule(method="fixed", lower=0.0, upper=1.0),
    D.AUTOMATION_FEASIBILITY: NormalizationRule(method="fixed", lower=1.0, upper=5.0),
    D.IMPLEMENTATION_COMPLEXITY: NormalizationRule(method="fixed", lower=1.0, upper=5.0,
                                                   direction="lower_is_better"),
    D.IMPLEMENTATION_COST: NormalizationRule(method="minmax", direction="lower_is_better"),
}

DEFAULT_POOLS: tuple[EffortPool, ...] = (
    EffortPool(pool_id="P_REGISTRATION", name="Manual invoice registration",
               description="Keying invoice header data into the ERP (recorded manual 'Invoice registered' events).",
               volume_metric="manual_registration_events_per_month", minutes_per_unit=6.0,
               minutes_basis="Assumed 6 min to capture header data of a PDF or scanned invoice by hand (typical 5-8 min)."),
    EffortPool(pool_id="P_SUPPLIER_ID", name="Manual supplier identification",
               description="Looking up the supplier master record for an invoice (manual 'Supplier identified' events).",
               volume_metric="manual_supplier_identification_events_per_month", minutes_per_unit=2.0,
               minutes_basis="Assumed 2 min per vendor lookup in the ERP."),
    EffortPool(pool_id="P_VALIDATION", name="Manual invoice validation",
               description="Manual checks of completeness, arithmetic, duplicates and VAT (manual 'Invoice validated' "
                           "events, including repeated validations).",
               volume_metric="manual_validation_events_per_month", minutes_per_unit=8.0,
               minutes_basis="Assumed 8 min per validation pass covering all checks."),
    EffortPool(pool_id="P_PO_MATCHING", name="Manual PO matching",
               description="Matching invoice lines to purchase-order lines (manual 'PO matched' events).",
               volume_metric="manual_po_matching_events_per_month", minutes_per_unit=5.0,
               minutes_basis="Assumed 5 min per invoice for a two-way match."),
    EffortPool(pool_id="P_GR_MATCHING", name="Manual goods-receipt matching",
               description="Checking invoiced quantities against goods receipts (manual 'Goods receipt matched' events).",
               volume_metric="manual_gr_matching_events_per_month", minutes_per_unit=4.0,
               minutes_basis="Assumed 4 min per invoice for the goods-receipt leg of a three-way match."),
    EffortPool(pool_id="P_EXCEPTION_HANDLING", name="Exception handling",
               description="Investigating and correcting exceptions (manual 'Exception detected', 'Invoice corrected' "
                           "and 'Internal clarification requested' events). Shared between opportunities by the measured "
                           "exception mix, so it is never counted twice.",
               volume_metric="manual_exception_events_per_month", minutes_per_unit=20.0,
               minutes_basis="Assumed 20 min per exception-handling event (investigation, correction, documentation)."),
    EffortPool(pool_id="P_SUPPLIER_CORRESPONDENCE", name="Supplier clarification correspondence",
               description="Reading and writing supplier clarification e-mails (discrepancies, missing PO, VAT, bank "
                           "details, duplicates). 'Supplier contacted' events describe the same e-mails and are not "
                           "counted again.",
               volume_metric="supplier_correspondence_emails_per_month", minutes_per_unit=12.0,
               minutes_basis="Assumed 12 min to read, research or write one clarification e-mail."),
    EffortPool(pool_id="P_STATUS_INQUIRY", name="Invoice status inquiries",
               description="Answering payment-status and overdue enquiries from e-mail and the service desk.",
               volume_metric="status_inquiries_per_month", minutes_per_unit=10.0,
               minutes_basis="Assumed 10 min to look up an invoice and reply."),
    EffortPool(pool_id="P_APPROVAL_ADMIN", name="Approval administration",
               description="Approval reminders and approval-workflow tickets. Approval routing itself is already "
                           "system-driven (manual_approval_request_share) and approvers' decisions stay human.",
               volume_metric="approval_admin_items_per_month", minutes_per_unit=10.0,
               minutes_basis="Assumed 10 min per reminder or workflow ticket."),
)

C = PoolClaim

DEFAULT_OPPORTUNITIES: tuple[Opportunity, ...] = (
    Opportunity(
        opportunity_id="OPP-01", name="Invoice data extraction",
        description="Capture invoice header and line data automatically from XRechnung, ZUGFeRD, PDF and scanned "
                    "invoices and identify the supplier.",
        automation_approach="Deterministic XML parsing for e-invoices, PDF text extraction and OCR with LLM assistance "
                            "for unstructured layouts; human review of low-confidence fields.",
        implemented_in_stage="Stage 5 (document intelligence)",
        volume_metric="invoices_per_month", error_metric="error_rate_capture", rework_metric="rework_rate_capture",
        standardization_metric="standardization_machine_readable_share",
        bottleneck_items=("01_received_to_registered",),
        pool_claims=(C(pool_id="P_REGISTRATION", share=1.0, basis="Registration is the data-capture step."),
                     C(pool_id="P_SUPPLIER_ID", share=1.0, basis="Supplier identification is part of capture."),
                     C(pool_id="P_EXCEPTION_HANDLING", share_metric="exception_mix_capture",
                       basis="Measured share of handled exceptions caused by data entry / calculation errors.")),
        automation_share=0.70, automation_feasibility=4, feasibility_confidence="medium",
        implementation_complexity=4, implementation_cost_eur=35000, recurring_cost_eur_per_year=6000,
        assumption_notes="Four formats incl. OCR for scans (17 % of invoices) make this the most complex build; "
                         "recurring cost covers OCR/LLM usage and template maintenance."),
    Opportunity(
        opportunity_id="OPP-02", name="Duplicate invoice detection",
        description="Detect duplicate invoices and duplicate payment references before posting and payment.",
        automation_approach="Deterministic rules on normalised invoice number, supplier, amount and date with fuzzy "
                            "matching; candidates routed to a reviewer.",
        implemented_in_stage="Stage 6 (exception agent)",
        volume_metric="invoices_per_month", error_metric="error_rate_duplicate", rework_metric="rework_rate_duplicate",
        standardization_metric="standardization_duplicate_key_complete_share",
        bottleneck_items=("02_registered_to_validated",),
        pool_claims=(C(pool_id="P_VALIDATION", share=0.15, basis="Assumed 15 % of a validation pass is duplicate checking."),
                     C(pool_id="P_EXCEPTION_HANDLING", share_metric="exception_mix_duplicate",
                       basis="Measured share of handled exceptions that were suspected duplicates.")),
        automation_share=0.80, automation_feasibility=5, feasibility_confidence="high",
        implementation_complexity=2, implementation_cost_eur=8000, recurring_cost_eur_per_year=1500,
        assumption_notes="Rule-based; Silver already computes duplicate candidates, so the build is small."),
    Opportunity(
        opportunity_id="OPP-03", name="Purchase order matching",
        description="Match invoices and invoice lines to purchase orders (two-way match) with price tolerances.",
        automation_approach="Deterministic PO reference resolution and line matching with configurable tolerances.",
        implemented_in_stage="Stage 6 (exception agent)",
        volume_metric="po_invoices_per_month", error_metric="error_rate_po_matching",
        rework_metric="rework_rate_po_matching", standardization_metric="standardization_po_reference_share",
        bottleneck_items=("02_registered_to_validated",),
        pool_claims=(C(pool_id="P_PO_MATCHING", share=1.0, basis="All manual PO matching."),
                     C(pool_id="P_EXCEPTION_HANDLING", share_metric="exception_mix_po_matching",
                       basis="Measured share of handled exceptions about missing/invalid PO or price variance.")),
        automation_share=0.70, automation_feasibility=4, feasibility_confidence="high",
        implementation_complexity=3, implementation_cost_eur=20000, recurring_cost_eur_per_year=3000,
        assumption_notes="Requires reliable PO references (98 % present) and ERP read access."),
    Opportunity(
        opportunity_id="OPP-04", name="Goods receipt matching",
        description="Match invoiced quantities to goods receipts to complete the three-way match for goods POs.",
        automation_approach="Deterministic quantity matching against accepted goods-receipt lines; partial deliveries "
                            "and missing receipts routed to the warehouse.",
        implemented_in_stage="Stage 6 (exception agent)",
        volume_metric="goods_po_invoices_per_month", error_metric="error_rate_gr_matching",
        rework_metric="rework_rate_gr_matching", standardization_metric="standardization_goods_receipt_available_share",
        bottleneck_items=("02_registered_to_validated",),
        pool_claims=(C(pool_id="P_GR_MATCHING", share=1.0, basis="All manual goods-receipt matching."),
                     C(pool_id="P_EXCEPTION_HANDLING", share_metric="exception_mix_gr_matching",
                       basis="Measured share of handled exceptions about missing receipts / quantity variances.")),
        automation_share=0.65, automation_feasibility=4, feasibility_confidence="medium",
        implementation_complexity=3, implementation_cost_eur=12000, recurring_cost_eur_per_year=2000,
        assumption_notes="Builds on PO matching; partial deliveries keep part of the work manual."),
    Opportunity(
        opportunity_id="OPP-05", name="VAT validation",
        description="Validate VAT IDs, VAT rates and VAT amounts against German rules and supplier master data.",
        automation_approach="Deterministic VAT-ID format/check-digit and rate rules, recomputation of VAT amounts; "
                            "optional VIES lookup.",
        implemented_in_stage="Stage 6 (exception agent)",
        volume_metric="invoices_per_month", error_metric="error_rate_vat", rework_metric="rework_rate_vat",
        standardization_metric="standardization_domestic_vat_share",
        bottleneck_items=("02_registered_to_validated",),
        pool_claims=(C(pool_id="P_VALIDATION", share=0.30, basis="Assumed 30 % of a validation pass is VAT checking."),
                     C(pool_id="P_EXCEPTION_HANDLING", share_metric="exception_mix_vat",
                       basis="Measured share of handled exceptions about VAT.")),
        automation_share=0.75, automation_feasibility=4, feasibility_confidence="high",
        implementation_complexity=2, implementation_cost_eur=10000, recurring_cost_eur_per_year=2000,
        assumption_notes="Cross-border invoices (17 %) need reverse-charge rules; recurring cost covers rule upkeep."),
    Opportunity(
        opportunity_id="OPP-06", name="Supplier communication",
        description="Draft supplier clarification e-mails (discrepancies, missing PO, VAT, bank details) for review.",
        automation_approach="LLM-drafted German/English e-mails from validated exception facts; a person reviews and "
                            "sends (never automatic).",
        implemented_in_stage="Stage 6 (exception agent, e-mail drafts)",
        volume_metric="supplier_correspondence_emails_per_month", error_metric=None,
        rework_metric="rework_rate_supplier_clarification",
        standardization_metric="standardization_categorised_correspondence_share",
        bottleneck_items=("Supplier contacted -> Clarification received",),
        pool_claims=(C(pool_id="P_SUPPLIER_CORRESPONDENCE", share=1.0, basis="All supplier clarification e-mails."),),
        automation_share=0.40, automation_feasibility=3, feasibility_confidence="low",
        implementation_complexity=3, implementation_cost_eur=15000, recurring_cost_eur_per_year=3000,
        assumption_notes="Drafting only: review and sending stay manual, and supplier response time is outside AP's "
                         "control. No error rate is measured for correspondence quality (missing metric)."),
    Opportunity(
        opportunity_id="OPP-07", name="Invoice status inquiries",
        description="Answer 'where is my invoice / when will it be paid' questions from controlled database lookups.",
        automation_approach="Bilingual chatbot over parameterised read-only queries; unresolved questions handed to AP.",
        implemented_in_stage="Stage 7 (chatbot)",
        volume_metric="status_inquiries_per_month", error_metric=None,
        rework_metric="rework_rate_repeat_status_inquiry",
        standardization_metric="standardization_invoice_linked_inquiry_share",
        bottleneck_items=("Payment scheduled -> Payment status requested",),
        pool_claims=(C(pool_id="P_STATUS_INQUIRY", share=1.0, basis="All status inquiries."),),
        automation_share=0.60, automation_feasibility=4, feasibility_confidence="medium",
        implementation_complexity=3, implementation_cost_eur=18000, recurring_cost_eur_per_year=3000,
        assumption_notes="Only 56 % of inquiries name an invoice; the rest need a person or a follow-up question. "
                         "No error rate is defined for inquiries (missing metric)."),
    Opportunity(
        opportunity_id="OPP-08", name="Approval routing",
        description="Route approvals by amount and cost centre, send reminders and escalate automatically.",
        automation_approach="Workflow rules for routing, automatic reminders at the SLA and escalation; approvers still "
                            "decide.",
        implemented_in_stage="Later stage (workflow integration; not in the current roadmap scope)",
        volume_metric="approval_invoices_per_month", error_metric="error_rate_approval",
        rework_metric="rework_rate_approval_chasing",
        standardization_metric="standardization_standard_approval_path_share",
        bottleneck_items=("Approval requested -> Approval reminder sent", "04_approval_requested_to_completed"),
        pool_claims=(C(pool_id="P_APPROVAL_ADMIN", share=1.0, basis="Approval reminders and workflow tickets."),),
        automation_share=0.50, automation_feasibility=4, feasibility_confidence="medium",
        implementation_complexity=2, implementation_cost_eur=12000, recurring_cost_eur_per_year=2000,
        assumption_notes="Routing is already system-driven in the event log; the remaining manual work is chasing."),
)

DEFAULT_FINANCIAL = FinancialAssumptions(
    currency="EUR",
    hourly_labour_cost=45.0,
    hourly_labour_cost_basis=("Illustrative fully loaded cost of a German AP clerk: about EUR 52,000 gross salary + "
                              "about 21 % employer social contributions + overhead = about EUR 72,000 per year over "
                              "about 1,600 productive hours. Planning assumption, not payroll data."),
    realizable_savings_factor=0.5,
    months_per_year=12,
    productive_hours_per_fte=1600.0,
    payback_horizon_months=36.0,
    analysis_horizon_years=3,
)

DEFAULT_SCENARIOS: tuple[Scenario, ...] = (
    Scenario(name="conservative",
             description="Shorter handling times, lower automation shares, little capacity converted to savings, "
                         "cost overruns, extra haircut for uncertain feasibility.",
             minutes_multiplier=0.8, automation_share_multiplier=0.8, realizable_savings_factor=0.3,
             implementation_cost_multiplier=1.3, recurring_cost_multiplier=1.2,
             confidence_adjustment={"high": 1.0, "medium": 0.85, "low": 0.6}),
    Scenario(name="base",
             description="Configured assumptions; automation share of low-confidence opportunities reduced by 20 %.",
             confidence_adjustment={"high": 1.0, "medium": 1.0, "low": 0.8}),
    Scenario(name="optimistic",
             description="Longer handling times, higher automation shares, more capacity converted to savings, "
                         "lower costs, no feasibility haircut.",
             minutes_multiplier=1.2, automation_share_multiplier=1.1, realizable_savings_factor=0.7,
             implementation_cost_multiplier=0.9, recurring_cost_multiplier=0.9,
             confidence_adjustment={"high": 1.0, "medium": 1.0, "low": 1.0}),
)


def default_config() -> PrioritizationConfig:
    return PrioritizationConfig(
        weights=ScoringWeights(weights=dict(DEFAULT_WEIGHTS)),
        normalization=dict(DEFAULT_NORMALIZATION),
        missing_policy="renormalize",
        financial=DEFAULT_FINANCIAL,
        scenarios=DEFAULT_SCENARIOS,
        pools=DEFAULT_POOLS,
        opportunities=DEFAULT_OPPORTUNITIES,
    )
