"""
Payment-term mapping for Zoho Creator Sales Inbox.

Only supported dropdown values are sent to Payment_Terms.
Any other payment wording extracted from the PDF is preserved in Notes.
This module does not update processing statuses or call the Creator API.
"""

FIELD_PAYMENT_TERMS = "Payment_Terms"
FIELD_NOTES = "Notes"

# These must exactly match the choices configured in the Creator dropdown.
VALID_PAYMENT_TERMS = {
    "net 15": "Net 15",
    "net 30": "Net 30",
    "net 45": "Net 45",
    "net 60": "Net 60",
}


def map_payment_terms(extracted_payment_terms, existing_notes=""):
    """
    Return only the Creator fields that should be updated.

    Supported dropdown choice:
        Payment_Terms = exact configured option

    Unsupported/custom wording:
        Append 'Payment Terms: <original wording>' to Notes.

    Empty input:
        Return {} and leave existing Creator values unchanged.
    """
    payment_terms = str(extracted_payment_terms or "").strip()
    notes = str(existing_notes or "").strip()

    if not payment_terms:
        return {}

    normalized = " ".join(payment_terms.casefold().split())

    if normalized in VALID_PAYMENT_TERMS:
        return {FIELD_PAYMENT_TERMS: VALID_PAYMENT_TERMS[normalized]}

    note_line = f"Payment Terms: {payment_terms}"
    existing_lines = {
        line.strip().casefold()
        for line in notes.splitlines()
        if line.strip()
    }

    if note_line.casefold() in existing_lines:
        return {}

    updated_notes = f"{notes}\\n{note_line}".strip()
    return {FIELD_NOTES: updated_notes}
