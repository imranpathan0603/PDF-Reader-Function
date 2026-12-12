"""
Picklist mapping helpers for Zoho Creator Sales Inbox.

Only exact dropdown values configured in Zoho Creator are sent to picklist fields.
Any unsupported wording extracted from the PDF is preserved in Notes.
This module does not call the Creator API.
"""

FIELD_PAYMENT_TERMS = "Payment_Terms"
FIELD_PAYMENT_TYPE = "Payment_Type"
FIELD_DELIVERY_METHOD = "Delivery_Method"
FIELD_NOTES = "Notes"

# Exact choices configured in Sales_Inbox1.Payment_Terms
VALID_PAYMENT_TERMS = {
    "net 15": "Net 15",
    "net 30": "Net 30",
    "net 45": "Net 45",
    "net 60": "Net 60",
}

# Exact choices configured in Sales_Inbox1.Payment_Type
VALID_PAYMENT_TYPES = {
    "advance against po": "Advance Against PO",
    "advance against bank guarantee": "Advance Against Bank Guarantee",
    "dap": "DAP",
    "before dispatch": "Before dispatch",
    "after dispatch": "After Dispatch",
    "after installation": "After Installation",
    "after commissioning": "After Commissioning",
    "other": "Other",
}

# Exact choices configured in Sales_Inbox1.Delivery_Method
VALID_DELIVERY_METHODS = {
    "standard shipping": "Standard Shipping",
    "courier": "Courier",
    "freight": "Freight",
    "n/a - service purchase": "N/A - Service Purchase",
}


def _append_note_line(existing_notes, label, raw_value):
    notes = str(existing_notes or "").strip()
    value = str(raw_value or "").strip()
    if not value:
        return notes

    note_line = f"{label}: {value}"
    existing_lines = {
        line.strip().casefold()
        for line in notes.splitlines()
        if line.strip()
    }
    if note_line.casefold() in existing_lines:
        return notes
    if not notes:
        return note_line
    return f"{notes}\n{note_line}"


def map_picklist_or_note(extracted_value, valid_choices, creator_field, note_label, existing_notes=""):
    """
    Map an extracted string to an exact Creator picklist choice.

    - Empty input: returns {} (leaves Creator field unset).
    - Exact (case-insensitive) match: returns {creator_field: exact_option}.
    - Unsupported wording: preserves "<note_label>: <value>" in Notes.
    """
    raw = str(extracted_value or "").strip()
    notes = str(existing_notes or "").strip()

    if not raw:
        return {}

    normalized = " ".join(raw.casefold().split())
    if normalized in valid_choices:
        return {creator_field: valid_choices[normalized]}

    updated_notes = _append_note_line(notes, note_label, raw)
    if updated_notes == notes:
        return {}
    return {FIELD_NOTES: updated_notes}


def map_payment_terms(extracted_payment_terms, existing_notes=""):
    """Map Payment_Terms to Sales_Inbox1 dropdown or preserve in Notes."""
    return map_picklist_or_note(
        extracted_value=extracted_payment_terms,
        valid_choices=VALID_PAYMENT_TERMS,
        creator_field=FIELD_PAYMENT_TERMS,
        note_label="Payment Terms",
        existing_notes=existing_notes,
    )


def map_payment_type(extracted_payment_type, existing_notes=""):
    """Map Payment_Type to Sales_Inbox1 dropdown or preserve in Notes."""
    return map_picklist_or_note(
        extracted_value=extracted_payment_type,
        valid_choices=VALID_PAYMENT_TYPES,
        creator_field=FIELD_PAYMENT_TYPE,
        note_label="Payment Type",
        existing_notes=existing_notes,
    )


def map_delivery_method(extracted_delivery_method, existing_notes=""):
    """Map Delivery_Method to Sales_Inbox1 dropdown or preserve in Notes."""
    return map_picklist_or_note(
        extracted_value=extracted_delivery_method,
        valid_choices=VALID_DELIVERY_METHODS,
        creator_field=FIELD_DELIVERY_METHOD,
        note_label="Delivery Method",
        existing_notes=existing_notes,
    )
