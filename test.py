"""
Zoho Creator Sales Inbox updater.

This module maps the extracted PDF data to the existing Sales Inbox parent
record and Sales_Order_Lines subform. It deliberately sends only fields whose
Creator API names are known from the supplied project code/screenshots.
"""

import json
import logging
import os
import re
from datetime import datetime

import requests

from item_master import (
    get_access_token,
    fetch_item_master,
    reconcile_so_items_with_item_master,
)

logger = logging.getLogger(__name__)


# ============================================================
# ZOHO CREATOR CONFIGURATION
# ============================================================

CREATOR_API_URL = os.getenv("CREATOR_API_URL", "https://www.zohoapis.in").rstrip("/")
CREATOR_OWNER = os.getenv("CREATOR_OWNER")
CREATOR_APP = os.getenv("CREATOR_APP")
CREATOR_ENVIRONMENT = os.getenv("CREATOR_ENVIRONMENT", "production")
CREATOR_SALES_INBOX_REPORT = os.getenv("CREATOR_SALES_INBOX_REPORT")

SALES_INBOX_LINES_FIELD = "Sales_Order_Lines"


# ============================================================
# SALES INBOX PARENT FIELD API NAMES
# ============================================================

FIELD_BILLING_ADDRESS = "Billing_Address"
FIELD_CURRENCY = "Currency"
FIELD_CUSTOMER_NAME = "Customer_Name"
FIELD_DELIVERY_DATE = "Delivery_Date"
FIELD_GSTIN = "GSTIN"
FIELD_NOTES = "Notes"
FIELD_PAYMENT_TERMS = "Payment_Terms"
FIELD_PAYMENT_TYPE = "Payment_Type"
FIELD_REFERENCE = "Reference"
FIELD_REFERENCE_DATE = "Reference_Date"
FIELD_SALES_ORDER_DATE = "Sales_Order_Date"
FIELD_SHIPPING_ADDRESS = "Shipping_Address"
FIELD_SHIPPING_GSTIN = "Shipping_GSTIN"

# Lookup fields are populated only when the caller supplies a real Creator ID.
FIELD_GST_TREATMENT = "GST_Treatment"
FIELD_PLACE_OF_SUPPLY = "Place_of_Supply"
FIELD_PROJECT_NAME = "Project_Name"
FIELD_RESPONSIBLE_PERSON = "Responsible_person"
FIELD_SALES_ORDER = "Sales_Order"
FIELD_BU_GROUP = "BU_Group"


# ============================================================
# SALES ORDER LINES SUBFORM FIELD API NAMES
# ============================================================

LINE_MATERIAL_TYPE = "Material_Type"
LINE_BALANCE_QTY = "Balance_Qty"
LINE_ZB_ID = "ZB_ID"
LINE_DESCRIPTION = "Description"
LINE_DISCOUNT = "Discount"
LINE_HSN_SAC = "HSN_SAC"
LINE_TOTAL_AMOUNT = "Total_Amount"
LINE_SALES_INBOX_ID = "Sales_Inbox_ID"
LINE_SO_PARENT_ID = "SO_Parent_ID"
LINE_TAX = "Tax"
LINE_NET_AMOUNT = "Net_Amount"
LINE_TAX_AMOUNT = "Tax_Amount"
LINE_DISCOUNT_PERCENT = "Discount_in_percent"
LINE_TOTAL_INVOICED_QTY = "Total_Invoiced_Qty"
LINE_INVOICE_STATUS = "Invoice_Status"
LINE_DELIVERY_DATE = "Delivery_Date"
LINE_RATE = "Rate"
LINE_QUANTITY = "Quantity"
LINE_UOM = "UOM"
LINE_TOTAL_INVOICED_PERCENT = "Total_Invoiced_Percent"
LINE_IS_IMPORTED = "Is_imported"
LINE_ITEM_NAME = "Item_Name"
LINE_SALES_ORDER_NO = "Sales_Order_No"
LINE_SALES_ORDER_PDF = "Sales_Order_PDF"
LINE_SELECT = "Select"
LINE_SENDER = "Sender_field"
LINE_SHIPPING_ADDRESS = "Shipping_Address"
LINE_SHIPPING_GSTIN = "Shipping_GSTIN"
LINE_STATUS = "Status"
LINE_SUBJECT = "Subject_field1"
LINE_TAXABLE_VALUE = "Taxable_Value"
LINE_TCS = "TCS"
LINE_TCS_AMOUNT = "TCS_Amount"
LINE_TDS = "TDS"
LINE_TDS_AMOUNT = "TDS_Amount"
LINE_TERMS_CONDITIONS = "Terms_Conditions"


# ============================================================
# BASIC CONVERSION HELPERS
# ============================================================

def _clean(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return value


def _to_number(value, default=None):
    if value in ("", None):
        return default
    if isinstance(value, bool):
        return int(value)
    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            value = re.sub(r"^[^\d\-+.(]*", "", value)
            return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value, default=None):
    number = _to_number(value, default=None)
    if number is None:
        return default
    try:
        return int(number)
    except (TypeError, ValueError, OverflowError):
        return default


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().casefold() in {"true", "1", "yes", "y"}
    return False


def _extract_record_id(record):
    if not isinstance(record, dict):
        return None

    for key in ("ID", "id", "Record_ID", "record_id", "Item_ID", "item_id"):
        value = record.get(key)
        if value in ("", None):
            continue
        if isinstance(value, (str, int, float)):
            return str(value)
        if isinstance(value, dict):
            nested = value.get("ID") or value.get("id") or value.get("value")
            if nested not in ("", None):
                return str(nested)
            return None


def convert_date(value):
    """Convert supported PDF dates to Creator's dd-MMM-yyyy format."""
    if not value:
        return None

    value = str(value).strip()
    formats = (
        "%d.%m.%Y",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d",
        "%d %b %Y",
        "%d %B %Y",
        "%d-%b-%Y",
        "%d/%b/%Y",
    )

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).strftime("%d-%b-%Y")
        except ValueError:
            continue
        return None


def _append_label_value(lines, label, value):
    value = _clean(value)
    if value in ("", None):
        return
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, default=str)
        text = f"{label}: {value}"
        if text.casefold() not in {entry.casefold() for entry in lines}:
            lines.append(text)


            # ============================================================
            # CREATOR ADDRESS HELPERS
            # ============================================================

def build_creator_address(
    address_line_1=None,
    address_line_2=None,
    city=None,
    state=None,
    postal_code=None,
    country=None,
):
    return {
        "address_line_1": address_line_1 or "",
        "address_line_2": address_line_2 or "",
        "district_city": city or "",
        "state_province": state or "",
        "postal_code": postal_code or "",
        "country": country or "",
    }


def parse_address_text(address):
    """
    Accept either a structured address dictionary or a multiline address.

    For multiline addresses, keep the original lines rather than guessing
    city/state/country positions. This prevents incorrect address splitting.
    """
    if not address:
        return {}

    if isinstance(address, dict):
        return {
            "address_line_1": _clean(address.get("address_line_1")),
            "address_line_2": _clean(address.get("address_line_2")),
            "district_city": _clean(address.get("city") or address.get("district_city")),
            "state_province": _clean(address.get("state") or address.get("state_province")),
            "postal_code": _clean(address.get("postal_code")),
            "country": _clean(address.get("country")),
        }

    lines = [line.strip() for line in str(address).splitlines() if line.strip()]
    if not lines:
        return {}

    result = {
        "address_line_1": lines[0] if len(lines) > 0 else "",
        "address_line_2": lines[1] if len(lines) > 1 else "",
        "district_city": "",
        "state_province": "",
        "postal_code": "",
        "country": "",
    }

    # Only infer a postal code when it is visibly present.
    for line in lines[2:]:
        postal_match = re.search(r"\b([A-Z0-9][A-Z0-9 -]{2,10})\b", line, re.I)
        if postal_match and re.search(r"\d", postal_match.group(1)):
            result["postal_code"] = postal_match.group(1).strip()
            remainder = (line[:postal_match.start()] + " " + line[postal_match.end():]).strip(" ,")
            if remainder and not result["district_city"]:
                result["district_city"] = remainder
                break

            # Preserve remaining lines conservatively. Do not guess which is state/country.
            if len(lines) > 2 and not result["district_city"]:
                result["district_city"] = lines[2]
                if len(lines) > 3 and not result["country"]:
                    # A country is copied only if the last line looks like a country label,
                    # not automatically assigned from an arbitrary address line.
                    last = lines[-1]
                    if len(last) <= 40 and not re.search(r"\d", last):
                        result["country"] = last

                        return result


def _address_payload(address):
    parsed = parse_address_text(address)
    if not parsed:
        return None
    return build_creator_address(
        address_line_1=parsed.get("address_line_1"),
        address_line_2=parsed.get("address_line_2"),
        city=parsed.get("district_city"),
        state=parsed.get("state_province"),
        postal_code=parsed.get("postal_code"),
        country=parsed.get("country"),
    )


# ============================================================
# BUILD SALES ORDER LINE
# ============================================================

def build_sales_order_line(line_data, sales_inbox_id, item_master_record=None):
    """Convert one extracted PDF row to a Sales_Order_Lines subform row."""
    if not isinstance(line_data, dict):
        raise ValueError("Sales Order line must be a dictionary.")

    row = {}
    item_master_id = _extract_record_id(item_master_record)

    if item_master_id:
        row[LINE_ITEM_NAME] = str(item_master_id)

        text_mappings = {
            LINE_DESCRIPTION: "description",
            LINE_HSN_SAC: "hsn_sac",
            LINE_INVOICE_STATUS: "invoice_status",
            LINE_SALES_ORDER_NO: "sales_order_no",
            LINE_SENDER: "sender",
            LINE_SHIPPING_ADDRESS: "shipping_address",
            LINE_SHIPPING_GSTIN: "shipping_gstin",
            LINE_STATUS: "status",
            LINE_SUBJECT: "subject",
            LINE_SALES_ORDER_PDF: "sales_order_pdf",
            LINE_TERMS_CONDITIONS: "terms_conditions",
        }

        for creator_field, source_key in text_mappings.items():
            value = _clean(line_data.get(source_key))
            if value:
                row[creator_field] = value

                numeric_mappings = {
                    LINE_QUANTITY: "quantity",
                    LINE_RATE: "rate",
                    LINE_DISCOUNT: "discount",
                    LINE_DISCOUNT_PERCENT: "discount_percent",
                    LINE_NET_AMOUNT: "net_amount",
                    LINE_TOTAL_AMOUNT: "total_amount",
                    LINE_TAX_AMOUNT: "tax_amount",
                    LINE_BALANCE_QTY: "balance_qty",
                    LINE_TOTAL_INVOICED_QTY: "total_invoiced_qty",
                    LINE_TOTAL_INVOICED_PERCENT: "total_invoiced_percent",
                    LINE_TAXABLE_VALUE: "taxable_value",
                    LINE_TCS: "tcs",
                    LINE_TCS_AMOUNT: "tcs_amount",
                    LINE_TDS: "tds",
                    LINE_TDS_AMOUNT: "tds_amount",
                }

                for creator_field, source_key in numeric_mappings.items():
                    value = _to_number(line_data.get(source_key))
                    if value is not None:
                        row[creator_field] = value

                        delivery_date = convert_date(line_data.get("delivery_date"))
                        if delivery_date:
                            row[LINE_DELIVERY_DATE] = delivery_date

                            # Tax may be a percentage, numeric rate or textual label depending on the
                            # Creator field configuration. Send only numeric values to this field.
                            tax_value = _to_number(line_data.get("tax"))
                            if tax_value is not None:
                                row[LINE_TAX] = tax_value

                                uom_id = _to_int(line_data.get("uom_id"))
                                if uom_id is not None:
                                    row[LINE_UOM] = uom_id

                                    sales_inbox_record_id = _to_int(sales_inbox_id)
                                    if sales_inbox_record_id is not None:
                                        row[LINE_SALES_INBOX_ID] = sales_inbox_record_id

                                        parent_id = _to_int(line_data.get("so_parent_id"))
                                        if parent_id is not None:
                                            row[LINE_SO_PARENT_ID] = parent_id

                                            zb_id = _to_int(line_data.get("zb_id"))
                                            if zb_id is not None:
                                                row[LINE_ZB_ID] = zb_id

                                                if "is_imported" in line_data and line_data.get("is_imported") not in ("", None):
                                                    row[LINE_IS_IMPORTED] = _as_bool(line_data.get("is_imported"))

                                                    return row


                                                # ============================================================
                                                # BUILD SALES INBOX HEADER
                                                # ============================================================

def build_sales_inbox_header(so_data):
    """
    Build the parent Sales Inbox record.

    Notes is the confirmed parent field for general notes and important
    unmatched PDF values. The supplied field list/code shows Terms_Conditions
    as a Sales_Order_Lines subform field, so line-specific terms are mapped
    to that subform field. Document-wide terms are retained in Notes with a
    clear label instead of incorrectly repeating them on every product row.
    """
    if not isinstance(so_data, dict):
        raise ValueError("so_data must be a dictionary.")

    record = {}

    # Billing and shipping addresses
    billing_payload = _address_payload(
        so_data.get("billing_address") or so_data.get("customer_address")
    )
    if billing_payload:
        record[FIELD_BILLING_ADDRESS] = billing_payload

        shipping_payload = _address_payload(so_data.get("shipping_address"))
        if shipping_payload:
            record[FIELD_SHIPPING_ADDRESS] = shipping_payload

            # Direct text fields
            direct_text_fields = {
                FIELD_GSTIN: "gstin",
                FIELD_SHIPPING_GSTIN: "shipping_gstin",
                FIELD_PAYMENT_TERMS: "payment_terms",
                FIELD_PAYMENT_TYPE: "payment_type",
                FIELD_REFERENCE: "reference_no",
            }
            for creator_field, source_key in direct_text_fields.items():
                value = _clean(so_data.get(source_key))
                if value:
                    record[creator_field] = value

                    # Date fields
                    date_fields = {
                        FIELD_SALES_ORDER_DATE: "sales_order_date",
                        FIELD_REFERENCE_DATE: "reference_date",
                        FIELD_DELIVERY_DATE: "delivery_date",
                    }
                    for creator_field, source_key in date_fields.items():
                        value = convert_date(so_data.get(source_key))
                        if value:
                            record[creator_field] = value

                            # Lookup fields: only send actual Creator record IDs.
                            lookup_fields = {
                                FIELD_CUSTOMER_NAME: "customer_id",
                                FIELD_CURRENCY: "currency_id",
                                FIELD_GST_TREATMENT: "gst_treatment_id",
                                FIELD_PLACE_OF_SUPPLY: "place_of_supply_id",
                                FIELD_PROJECT_NAME: "project_id",
                                FIELD_RESPONSIBLE_PERSON: "responsible_person_id",
                                FIELD_SALES_ORDER: "sales_order_id",
                                FIELD_BU_GROUP: "bu_group_id",
                            }
                            for creator_field, source_key in lookup_fields.items():
                                value = so_data.get(source_key)
                                if value not in ("", None):
                                    record[creator_field] = str(value)

                                    # Notes: combine general notes, document-wide terms and unmatched important
                                    # information in labelled format. Deduplicate exact repeated lines.
                                    note_lines = []
                                    _append_label_value(note_lines, "Document Type", so_data.get("document_type"))

                                    notes_content = _clean(so_data.get("notes_content"))
                                    if notes_content:
                                        for line in str(notes_content).splitlines():
                                            line = line.strip()
                                            if line and line.casefold() not in {x.casefold() for x in note_lines}:
                                                note_lines.append(line)

                                                # Terms_Conditions is confirmed in the line subform mapping, not confirmed
                                                # as a parent field. Keep document-wide terms safely in Notes.
                                                terms_conditions = _clean(so_data.get("terms_conditions"))
                                                if terms_conditions:
                                                    _append_label_value(note_lines, "Terms & Conditions", terms_conditions)

                                                    unmapped = so_data.get("unmapped_important_data") or []
                                                    if isinstance(unmapped, str):
                                                        unmapped = [unmapped]
                                                        for entry in unmapped:
                                                            entry = str(entry).strip()
                                                            if entry and entry.casefold() not in {x.casefold() for x in note_lines}:
                                                                note_lines.append(entry)

                                                                if note_lines:
                                                                    record[FIELD_NOTES] = "\n".join(note_lines)

                                                                    logger.info("Sales Inbox header payload: %s", json.dumps(record, ensure_ascii=False, default=str))
                                                                    return record


                                                                # ============================================================
                                                                # BUILD SALES ORDER LINES
                                                                # ============================================================

def build_sales_order_lines(so_data, reconciliation_result, sales_inbox_id):
    if not isinstance(so_data, dict):
        raise ValueError("so_data must be a dictionary.")

    so_lines = so_data.get("so_lines", [])
    if not isinstance(so_lines, list):
        raise ValueError("so_data['so_lines'] must be a list.")

    reconciliation = (
        reconciliation_result.get("reconciliation", [])
        if isinstance(reconciliation_result, dict)
        else []
    )

    # Reconciliation results are keyed by original PDF line number.
    item_master_by_line = {}
    for result in reconciliation:
        if not isinstance(result, dict):
            continue
        try:
            line_number = int(result.get("line_number"))
        except (TypeError, ValueError):
            continue
        item_master_by_line[line_number] = result.get("item_master")

        subform_rows = []
        for index, line_data in enumerate(so_lines, start=1):
            if hasattr(line_data, "model_dump"):
                line_data = line_data.model_dump()
                if not isinstance(line_data, dict):
                    logger.warning("Skipping invalid PDF Sales Order line %s", index)
                    continue

                row = build_sales_order_line(
                    line_data=line_data,
                    sales_inbox_id=sales_inbox_id,
                    item_master_record=item_master_by_line.get(index),
                )
                if row:
                    subform_rows.append(row)

                    logger.info(
                        "Built %s Sales_Order_Lines rows from %s extracted PDF lines",
                        len(subform_rows),
                        len(so_lines),
                    )
                    logger.info("Sales_Order_Lines payload: %s", json.dumps(subform_rows, ensure_ascii=False, default=str))
                    return subform_rows


                # ============================================================
                # UPDATE SALES INBOX
                # ============================================================

def update_sales_inbox(
    sales_inbox_id,
    so_data,
    item_master_records=None,
    reconciliation_result=None,
):
    if not sales_inbox_id:
        raise ValueError("sales_inbox_id is required.")
    if not isinstance(so_data, dict):
        raise ValueError("so_data must be a dictionary.")
    if not CREATOR_OWNER:
        raise RuntimeError("Missing environment variable: CREATOR_OWNER")
    if not CREATOR_APP:
        raise RuntimeError("Missing environment variable: CREATOR_APP")
    if not CREATOR_SALES_INBOX_REPORT:
        raise RuntimeError("Missing environment variable: CREATOR_SALES_INBOX_REPORT")

    token_data = get_access_token()
    access_token = token_data.get("access_token")
    if not access_token:
        raise RuntimeError("Access token missing from token response.")

    api_base = (token_data.get("api_domain") or CREATOR_API_URL).rstrip("/")
    url = (
        f"{api_base}/creator/v2.1/data/"
        f"{CREATOR_OWNER}/{CREATOR_APP}/report/"
        f"{CREATOR_SALES_INBOX_REPORT}/{sales_inbox_id}"
    )

    headers = {
        "Authorization": f"Zoho-oauthtoken {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if CREATOR_ENVIRONMENT.strip().lower() != "production":
        headers["environment"] = CREATOR_ENVIRONMENT

        record = build_sales_inbox_header(so_data)
        sales_order_lines = build_sales_order_lines(
            so_data=so_data,
            reconciliation_result=reconciliation_result or {},
            sales_inbox_id=sales_inbox_id,
        )

        # Do not overwrite an existing subform with an empty list if extraction
        record["From_PDF"] = True

        # returned no line rows.
        if sales_order_lines:
            record[SALES_INBOX_LINES_FIELD] = sales_order_lines


            if not record:
                raise ValueError("No mapped Sales Inbox fields were found; refusing to send an empty update.")

            payload = {
                "data": record,
                "skip_workflow": ["all"],

            }

            logger.info("Updating Sales Inbox %s with fields: %s", sales_inbox_id, list(record.keys()))

            try:
                response = requests.patch(url, headers=headers, json=payload, timeout=60)
            except requests.RequestException as exc:
                raise RuntimeError(f"Sales Inbox update request failed: {exc}") from exc

            if response.status_code not in (200, 201):
                raise RuntimeError(
                    f"Sales Inbox update failed. HTTP {response.status_code}: {response.text[:5000]}"
                )

            try:
                body = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    f"Sales Inbox API returned invalid JSON: {response.text[:5000]}"
                ) from exc

            if not isinstance(body, dict):
                raise RuntimeError("Sales Inbox API returned an invalid response.")
            if str(body.get("code", "")) not in ("3000", "0"):
                raise RuntimeError(f"Sales Inbox update returned an error: {body}")

            return {
                "success": True,
                "sales_inbox_id": str(sales_inbox_id),
                "sales_order_lines_count": len(sales_order_lines),
                "updated_fields": list(record.keys()),
                "creator_response": body,
            }


def process_sales_inbox_so(
    sales_inbox_id,
    so_data,
    item_master_records=None,
    reconciliation_result=None,
):
    """Run reconciliation if needed, then update the existing Sales Inbox row."""
    if not sales_inbox_id:
        raise ValueError("Sales Inbox ID is required.")
    if not isinstance(so_data, dict):
        raise ValueError("so_data must be a dictionary.")

    try:
        if item_master_records is None:
            item_master_records = fetch_item_master(max_pages=50, page_size=1000)

            if reconciliation_result is None:
                reconciliation_result = reconcile_so_items_with_item_master(
                    so_lines=so_data.get("so_lines", []),
                    item_master_records=item_master_records,
                )

                return update_sales_inbox(
                    sales_inbox_id=sales_inbox_id,
                    so_data=so_data,
                    item_master_records=item_master_records,
                    reconciliation_result=reconciliation_result,
                )
    except Exception as exc:
        raise RuntimeError(f"Sales Inbox processing failed: {exc}") from exc
