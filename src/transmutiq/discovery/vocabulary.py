"""Controlled vocabulary of the Stage 3 Discover layer.

Activity names, outcomes, exception categories and the rules that relate them
(normalisation synonyms, equivalent activities for cross-source duplicate
detection, rework categories, waiting-time segments). Everything that the
event extraction, normalisation and the SQL analytics must agree on lives here,
so a change is made in one place and is visible in review.
"""

from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# Activities
# ---------------------------------------------------------------------------
#: Activities recorded by the operational systems (ERP, workflow, inbox, gateway, bank interface).
OPERATIONAL_ACTIVITIES: Final[tuple[str, ...]] = (
    "Invoice received", "Invoice registered", "Supplier identified", "Exception detected",
    "Internal clarification requested", "Supplier contacted", "Clarification received", "Invoice corrected",
    "Invoice validated", "PO matched", "Goods receipt matched", "Approval requested", "Approval reminder sent",
    "Approval escalated", "Approval completed", "Invoice posted", "Payment scheduled", "Payment completed",
    "Payment failed", "Invoice rejected",
)

#: Activities that may be extracted from e-mails and support tickets. A communication
#: describes or constitutes these business events; the list is closed so that an
#: extractor (rules or LLM) cannot invent new activity names.
COMMUNICATION_ACTIVITIES: Final[tuple[str, ...]] = (
    "Invoice received",
    "Supplier contacted",
    "Clarification received",
    "Internal clarification requested",
    "Missing PO identified",
    "Goods receipt requested",
    "Goods receipt confirmed",
    "Approval requested",
    "Approval reminder sent",
    "Approval escalated",
    "Approval delay reported",
    "Approval completed",
    "Invoice corrected",
    "Invoice rejected",
    "Duplicate invoice notified",
    "Payment status requested",
    "Payment status provided",
    "Payment reminder received",
    "Payment completed",
    "Payment failed",
    "Payment failure reported",
    "E-invoice import error reported",
    "E-invoice import resolved",
    "Supplier master data change requested",
    "Supplier master data updated",
    "Supplier query received",
)

CANONICAL_ACTIVITIES: Final[tuple[str, ...]] = tuple(dict.fromkeys(OPERATIONAL_ACTIVITIES + COMMUNICATION_ACTIVITIES))

#: Spelling variants mapped to canonical names (case- and whitespace-insensitive lookup).
ACTIVITY_SYNONYMS: Final[dict[str, str]] = {
    "invoice receipt": "Invoice received",
    "receive invoice": "Invoice received",
    "rechnung eingegangen": "Invoice received",
    "register invoice": "Invoice registered",
    "validate invoice": "Invoice validated",
    "invoice validation": "Invoice validated",
    "approval request": "Approval requested",
    "request approval": "Approval requested",
    "approve invoice": "Approval completed",
    "invoice approved": "Approval completed",
    "approval delayed": "Approval delay reported",
    "post invoice": "Invoice posted",
    "pay invoice": "Payment completed",
    "payment executed": "Payment completed",
    "clarification requested": "Supplier contacted",
    "supplier clarification requested": "Supplier contacted",
    "payment status enquiry": "Payment status requested",
    "payment status inquiry": "Payment status requested",
}


def normalize_activity(raw: str | None) -> str | None:
    """Return the canonical activity name, or ``None`` when the name is not in the vocabulary."""
    if raw is None:
        return None
    key = " ".join(str(raw).split())
    if not key:
        return None
    lowered = key.lower()
    for name in CANONICAL_ACTIVITIES:
        if name.lower() == lowered:
            return name
    return ACTIVITY_SYNONYMS.get(lowered)


#: Pairs of activities that describe the same business event when they occur in the
#: same case close together, although the sources name them differently
#: (e.g. the warehouse e-mail "please confirm the goods receipt" is the ERP event
#: "Internal clarification requested"). Used only for duplicate-candidate detection.
EQUIVALENT_ACTIVITIES: Final[tuple[frozenset[str], ...]] = (
    frozenset({"Goods receipt requested", "Internal clarification requested"}),
    frozenset({"Goods receipt confirmed", "Clarification received"}),
)


def same_business_event(a: str, b: str) -> bool:
    return a == b or any(a in group and b in group for group in EQUIVALENT_ACTIVITIES)


# ---------------------------------------------------------------------------
# Outcomes, exception categories, roles
# ---------------------------------------------------------------------------
OUTCOMES: Final[tuple[str, ...]] = (
    "completed", "approved", "rejected", "on_hold", "failed", "requested", "informational",
)

#: Exception categories used by the operational systems plus categories that only
#: communications reveal. ``None`` means "no exception stated".
EXCEPTION_CATEGORIES: Final[tuple[str, ...]] = (
    "data_entry_error", "price_variance", "quantity_variance", "clarification_needed", "missing_goods_receipt",
    "po_reference_invalid", "missing_po", "bank_details_issue", "calculation_error", "vat_issue",
    "duplicate_suspected", "supplier_data_mismatch", "approval_delay", "e_invoice_validation_error",
    "payment_returned", "overdue_payment",
)

SYSTEM_ROLE: Final[str] = "System"
SUPPLIER_ROLE: Final[str] = "Supplier"

# ---------------------------------------------------------------------------
# Analytics definitions (mirrored in sql/discovery; tests keep them in sync)
# ---------------------------------------------------------------------------
#: Rework categories: a repeat of any of these activities in one case counts as rework of that category.
REWORK_CATEGORIES: Final[dict[str, str]] = {
    "Invoice validated": "repeated_validation",
    "Invoice registered": "repeated_registration",
    "Supplier contacted": "repeated_supplier_clarification",
    "Clarification received": "repeated_supplier_clarification",
    "Approval requested": "repeated_approval_request",
    "Approval completed": "repeated_approval_request",
    "PO matched": "repeated_po_matching",
    "Goods receipt matched": "repeated_po_matching",
    "Invoice corrected": "invoice_correction",
    "Exception detected": "repeated_exception_handling",
    "Payment status requested": "repeated_payment_enquiry",
}

#: Waiting-time segments (name, start activity, end activity). Elapsed time is measured from the
#: first occurrence of the start activity to the first occurrence of the end activity after it.
WAITING_SEGMENTS: Final[tuple[tuple[str, str, str], ...]] = (
    ("01_received_to_registered", "Invoice received", "Invoice registered"),
    ("02_registered_to_validated", "Invoice registered", "Invoice validated"),
    ("03_validated_to_approval_requested", "Invoice validated", "Approval requested"),
    ("04_approval_requested_to_completed", "Approval requested", "Approval completed"),
    ("05_approval_completed_to_posted", "Approval completed", "Invoice posted"),
    ("06_posted_to_payment_completed", "Invoice posted", "Payment completed"),
    ("07_received_to_payment_completed", "Invoice received", "Payment completed"),
)
