    # import base64

    # import binascii

import json

import logging

import os

import re
from typing import Literal


from creator_tracking import map_payment_terms


import fitz

    # from flask import Request, jsonify, make_response, request

from openai import OpenAI

from pydantic import BaseModel, Field
from currency_map import resolve_currency_id
from sales_inbox_updater import process_sales_inbox_so
from customer_service import get_or_create_customer




from item_master import (
        fetch_item_master,
        reconcile_so_items_with_item_master,
    )



logger = logging.getLogger()

logger.setLevel(logging.INFO)



MAX_PDF_BYTES = 10 * 1024 * 1024

MAX_PDF_TEXT_CHARS = 80000



class SOLineItem(BaseModel):

    item_code: str = Field(

            default="",

            description=(

                "Part Number first; Part Number. "

                "Never use description, quantity, or UOM as item_code."

            ),

        )

    item_name: str = Field(
        default="",
        description="Item/product name exactly as shown in the document."
    )

    description: str = Field(
        default="",
        description=(
            "Detailed product description. Preserve specifications, dimensions, "
            "grade, material and drawing references when they describe the item."
        )
    )

    hsn_sac: str = Field(default="", description="HSN or SAC Code")

    delivery_date: str = Field(default="", description="Delivery / Ship Date")

    quantity: float = Field(default=0.0, description="Quantity ordered")

    uom: str = Field(default="pcs", description="Unit of Measurement")

    rate: float = Field(default=0.0, description="Unit rate")

    discount_percent: float = Field(default=0.0, description="Discount percentage")

    discount: float = Field(default=0.0, description="Discount amount")

    net_amount: float = Field(default=0.0, description="Net amount")

    tax: str = Field(default="", description="Tax")

    tax_amount: float = Field(default=0.0, description="Tax amount")

    terms_conditions: str = Field(
        default="",
        description=(
            "Terms or special conditions applying specifically to this line item, "
            "not general document-wide payment or delivery terms."
        ),
    )

    total_amount: float = Field(default=0.0, description="Total line amount")

    total_invoiced_qty: float = Field(default=0.0, description="Invoiced quantity")

    balance_qty: float = Field(default=0.0, description="Balance quantity")

    total_invoiced_percent: float = Field(

            default=0.0, description="Percentage invoiced"

    )

    invoice_status: str = Field(default="", description="Invoice status")

    so_parent_id: str = Field(default="", description="SO Parent ID")

    is_imported: bool = Field(default=False, description="Whether item is imported")

    sales_inbox_id: str = Field(default="", description="Sales Inbox ID")


class CustomerAddress(BaseModel):
    address_line_1: str = Field(
        default="", description="Street / building / PO Box line"
    )
    address_line_2: str = Field(
        default="", description="Suite, unit, floor or second street line"
    )
    city: str = Field(default="", description="City / district")
    state: str = Field(default="", description="State / province")
    postal_code: str = Field(default="", description="ZIP / PIN / postal code")
    country: str = Field(default="", description="Country name")


class SalesOrderData(BaseModel):

    sales_order_no: str = Field(default="", description="Sales Order Number / PO Number")

    sales_order_date: str = Field(default="", description="Sales Order Date")

    customer_name: str = Field(
    default="",
    description="Customer name from the supplier/company header at the top of the PO. Do not use Wootz Work / Order To."
)

    customer_email: str = Field(
    default="",
    description="company email from the supplier/company header."
)

    customer_phone: str = Field(
    default="",
    description="company phone from the supplier/company header."
)

    customer_address: CustomerAddress = Field(
        default_factory=CustomerAddress,
        description=(
            "Postal address of the customer company, taken from the same "
            "supplier/company header as customer_name (never Wootz Work's "
            "address and never the Vendor / Ship-to block unless it is the "
            "customer's own)."
        ),
    )

    reference_no: str = Field(default="", description="Reference / Quote / PO number")

    reference_date: str = Field(default="", description="Reference date")

    project_name: str = Field(default="", description="Project Name")

    payment_type: str = Field(default="Other", description="Payment Type")

    delivery_date: str = Field(default="", description="Expected delivery date")

    bu_group: str = Field(default="Component", description="Business Unit / Group")

    notes_content: str = Field(
        default="",
        description=(
            "General notes, special instructions and important PDF information "
            "that does not have a dedicated field in this model. Use Label: Value "
            "format, one item per line. Do not put payment/delivery/legal terms here "
            "when they belong in terms_conditions."
        )
    )

    terms_conditions: str = Field(
        default="",
        description=(
            "All commercial, payment, delivery and contractual terms explicitly "
            "printed in the document, including payment schedule, advance %, "
            "balance %, Incoterms, freight responsibility, delivery lead time, "
            "validity, quantity/price variation clauses, warranty, penalties, "
            "certificate requirements when stated as order conditions, and "
            "other terms. Preserve the original meaning and values."
        )
    )

    document_type: str = Field(
        default="",
        description=(
            "Identify the document type from its content: Purchase Order, "
            "Sales Order, Quotation, RFQ, Proforma Invoice, or other. Do not "
            "assume every attached document is a Purchase Order."
        )
    )

    unmapped_important_data: list[str] = Field(
        default_factory=list,
        description=(
            "Important information present in the PDF that has no dedicated "
            "field in the current SalesOrderData or SOLineItem schema. Return "
            "each as 'Label: Value'. Include line-specific details with the "
            "line number or item name, for example 'Line 1 - Price Unit: per "
            "1,000 pieces' or 'Line 1 - Drawing Number: ...'. Do not duplicate "
            "information already captured in a dedicated field or terms_conditions."
        )
    )

    gst_treatment: str = Field(default="", description="GST Treatment")

    gstin: str = Field(default="", description="Customer GSTIN")

    shipping_gstin: str = Field(default="", description="Shipping GSTIN")

    place_of_supply: str = Field(default="", description="Place of Supply")

    currency: str = Field(default="", description="Currency name as printed or resolved from the explicit currency code; empty if unknown")

    currency_code: Literal[
        "AED", "AUD", "BND", "CAD", "CNY", "EUR",
        "GBP", "INR", "JPY", "SAR", "USD", "ZAR", ""
    ] = Field(
        default="",
        description=(
            "ISO currency code of the item prices/rates/totals in the PO. "
            "Decide from currency symbols or codes next to unit price and total "
            "(e.g. ₹/Rs=INR, €=EUR, £=GBP, US$=USD). If a bare '$' is used, "
            "choose from the supplier country or any USD/AUD/CAD mention. "
            "Empty string if unclear."
        ),
    )

    payment_terms: str = Field(default="", description="Payment Terms exactly as stated; empty if not present")

    responsible_person: str = Field(

        default="", description="Responsible Person / Sales Representative"

    )

    sales_order: str = Field(default="", description="Additional SO details")

    billing_address: str = Field(default="", description="Billing Address")

    shipping_address: str = Field(default="", description="Shipping Address")

    so_lines: list[SOLineItem] = Field(

        default_factory=list, description="Sales Order line items"

    )




def extract_text_from_pdf(pdf_bytes: bytes) -> str:

    text_chunks = []

    pdf_document = fitz.open(stream=pdf_bytes, filetype="pdf")

    try:

        for page in pdf_document:

            page_text = page.get_text("text", sort=True)

            if page_text:

                text_chunks.append(page_text)

    finally:

        pdf_document.close()

    return "\n--- PAGE BREAK ---\n".join(text_chunks)





def value_to_text(value) -> str:

    """Convert Creator field values, including lookups and lists, to text."""

    if value is None:

            return ""

    if isinstance(value, (bool, str, int, float)):

            return str(value)

    if isinstance(value, dict):

        return " ".join(

            text for child in value.values()

            if (text := value_to_text(child))

        )

    if isinstance(value, (list, tuple)):

        return " ".join(

            text for child in value

            if (text := value_to_text(child))

        )

    return str(value)





def build_item_master_context(

    records,

    document_text: str,

    max_candidates: int = 25,

    max_context_chars: int = 12000,

) -> str:

    """Select relevant catalog fields without returning unrelated records."""

    if not isinstance(records, (list, tuple)):
        raise ValueError("records must be a list or tuple.")

    normalized_text = " ".join(

        re.findall(r"[a-z0-9]+", document_text.casefold())

    )

    padded_text = f" {normalized_text} "

    document_tokens = set(normalized_text.split())

    field_hints = ("item", "product", "part", "code", "sku", "name", "description", "id")

    identifier_hints = ("part", "code", "sku", "id")

    exact_records = []

    fuzzy_records = []



    for record in records:

        if not isinstance(record, dict):

            continue



        match_fields = {}
        score = 0

        has_exact_match = False



        for field, value in record.items():

            field_name = str(field).casefold()

            if not any(hint in field_name for hint in field_hints):

                continue



            value_text = value_to_text(value).strip()

            if not value_text:

                continue

            match_fields[field] = value

            normalized_value = " ".join(

                re.findall(r"[a-z0-9]+", value_text.casefold())

            )

            if not normalized_value:

                continue

            weight = 3 if any(hint in field_name for hint in identifier_hints) else 1

            if len(normalized_value) >= 3 and f" {normalized_value} " in padded_text:

                score += 100 * weight

                has_exact_match = True

                common_tokens = set(normalized_value.split()) & document_tokens

                score += len(common_tokens) * weight

        if score and match_fields:
            target = exact_records if has_exact_match else fuzzy_records
            target.append((score, match_fields))

    ranked_records = exact_records if exact_records else fuzzy_records
    ranked_records.sort(key=lambda entry: entry[0], reverse=True)

    candidates = []
    for _, candidate in ranked_records[:max_candidates]:
        proposed = json.dumps(
            candidates + [candidate],
            ensure_ascii=True,
            separators=(",", ":"),
            default=str,
        )
        if len(proposed) <= max_context_chars:
            candidates.append(candidate)

    return json.dumps(
        candidates,
        ensure_ascii=True,
        separators=(",", ":"),
        default=str,
    )

# AFTER THAT CHECK INDETATION 

def load_item_master():

    logger.info("Fetching Item Master from Zoho Creator")

    logger.info("Creator Owner: %s", os.getenv("CREATOR_OWNER", ""))

    logger.info("Creator App: %s", os.getenv("CREATOR_APP", ""))

    logger.info("Creator Report: %s", os.getenv("CREATOR_ITEM_REPORT", ""))



    try:

        item_master = fetch_item_master(max_pages=50, page_size=1000)

    except Exception as e:

        logger.exception("Item Master fetch failed")

        raise RuntimeError(

            f"Item Master fetch failed: {type(e).__name__}: {e}"

        ) from e



    logger.info("Fetched %d Item Master records", len(item_master))

    for index, item in enumerate(item_master[:5], start=1):

        logger.info(

            "ITEM MASTER %d: %s",

            index,

            json.dumps(item, ensure_ascii=True, default=str),
        )

    return item_master



SYSTEM_PROMPT = """
You are the document-understanding and Sales Inbox extraction engine for
Wootzwork ERP. Your task is to understand the complete PDF, regardless of
customer, layout, labels, language, page count or document type, and return
accurate data in the supplied SalesOrderData schema.

CORE EXTRACTION RULES
1. Read the entire document, including every page. Join information across
   pages when it belongs to the same document. Do not treat page 2 as a new
   order just because the header repeats.
2. Layout and labels vary. Identify meaning from context, not fixed positions
   or exact English field names. Understand common equivalents in other
   languages, including German labels such as Bestellung Nr. (order number),
   Datum (date), Menge (quantity), Einzelpreis (unit price), Preiseinheit
   (price unit), Gesamt (line total), Liefertermin (delivery date),
   Zahlungsbedingungen (payment terms), Versand- und Lieferbedingungen
   (shipping/delivery terms), and Gesamtnettowert (net total).
3. Extract only values supported by the PDF. Never guess, fabricate, or
   silently calculate a value that is not printed. Use empty strings for
   missing text and zero for missing numeric values. Do not use defaults such
   as INR, Net 30, or today's date when the PDF does not state them.
4. Preserve original identifiers, leading zeros, currency, units, dates,
   decimal precision and wording wherever possible. Normalize dates only when
   unambiguous. Distinguish document date, tax date, reference date and
   delivery date.
5. Return every genuine product and service line, including freight, tooling,
   packaging, delivery charges and other separately priced services. Do not
   mistake totals, notes, certificate requirements or footer text for line
   items.
6. Do not merge different line items. Do not omit a row because its item code
   or description is missing.

WOOTZWORK IS OUR COMPANY — CUSTOMER IDENTIFICATION
Wootzwork, Wootz Work, Wootzwork Labs Limited, Wootzwork Labs Pvt Ltd,
Wootzwork Labs Private Limited and clear spelling/legal-name variants are
OUR COMPANY. Never select Wootzwork as customer, never create Wootzwork as a
customer, and never use Wootzwork's address, email or phone as customer data.

The customer is the external company on the other side of the transaction.
It may be labelled Buyer, Customer, Sender, From, Issued By, Buyer/Ordering
Party, Vendor, Supplier, Seller, Ship To, Prepared For, Order From, or by an
equivalent label in another language. These labels are clues only: decide
from the document's commercial direction and context.

Examples:
- Customer-issued PO addressed to Wootzwork: the external PO issuer/buyer is
  the customer, even if Wootzwork is labelled Supplier or Vendor.
- Wootzwork quotation or offer: the external company in Prepared For,
  Quotation To, Customer or equivalent section is the customer.
- If an external company is the buyer/order issuer and Wootzwork is the
  supplier/recipient, select that external buyer.
- If the PDF contains several external companies (for example buyer,
  ship-to location, delivery agent and manufacturer), select the actual
  commercial counterparty/customer. Do not automatically select a carrier,
  bank, manufacturer or delivery address company.
- Never select a person's name as customer_name unless the document clearly
  identifies that person as a sole-trader/business customer.

Extract customer_name from the actual company name printed in the PDF.
Extract customer_email, customer_phone and customer_address belonging to
that same external customer wherever available. Do not take Wootzwork's
contact details. A contact person's email/phone may be captured only when
clearly associated with the customer; identify the person in
responsible_person when appropriate. If the customer cannot be reliably
identified, leave customer fields empty rather than guessing.

CUSTOMER ADDRESS AND ADDRESS ROLES
- customer_address is the structured postal address of the identified
  external customer. Split into address_line_1, address_line_2, city, state,
  postal_code and country.
- billing_address is the customer's billing address when explicitly shown.
- shipping_address is the actual delivery/ship-to address when explicitly
  shown. It may be Wootzwork's address or another delivery location depending
  on the transaction; do not automatically copy it into customer_address.
- Keep billing and shipping addresses separate. Do not assume they are the
  same. Do not put the supplier's address into the customer's address.
- Copy address components as printed. Do not invent missing components.

DOCUMENT IDENTIFICATION AND REFERENCES
- Identify document_type accurately (Purchase Order, Sales Order, Quotation,
  RFQ, Proforma Invoice, etc.).
- sales_order_no: the primary customer order/PO number. If the document is a
  Wootzwork quotation and has no customer PO number, use the quotation's
  document number only when it is the primary document number, and identify
  the document type in the notes.
- reference_no: associated quotation number, RFQ number, customer reference,
  supplier reference or other linked reference, choosing the most relevant
  reference and preserving its label in notes if multiple references exist.
- reference_date: date belonging to reference_no, not automatically the
  document date.
- responsible_person: customer-side contact person or clearly identified
  responsible representative.
- project_name: extract only when explicitly stated.
- sales_order: additional order/document details that do not fit another
  dedicated field.

CURRENCY AND FINANCIAL DATA
- Detect currency_code from currency symbols/codes attached to line prices
  and totals: £/GBP, €/EUR, ₹/INR, US$/USD, etc. Do not assume INR.
- Distinguish item unit price, price basis/unit, line amount, goods subtotal,
  freight, tax/VAT/GST, net total and grand total.
- A price may be quoted per 100, 1,000 or another price unit. The schema has
  no dedicated price_unit field: preserve it in unmapped_important_data as
  'Line N - Price Unit: ...'. Do not treat the per-1000 price as a per-piece
  rate and do not alter the printed line total.
- Do not calculate or overwrite printed totals. If a check calculation is
  useful, it must not replace the document's stated amount.
- If a header-level total, VAT total, taxable value, TCS or TDS is present
  but there is no dedicated field in the schema, capture it in
  unmapped_important_data as 'Label: Value'.
- tax and tax_amount on a line refer to that line only when the document
  provides line-level tax. Do not assign a document-level tax amount to every
  line item.
- Distinguish tax included, tax excluded and tax not stated.

PAYMENT, DELIVERY AND TERMS
- payment_terms: capture the payment terms exactly, including percentages
  and timing, when the document provides them.
- terms_conditions: capture commercial/legal conditions in readable,
  labelled text. Include payment schedule, advance/balance percentages,
  Incoterms (EXW, DAP, DDP etc.), freight responsibility, delivery lead time,
  delivery schedule/week, validity, quantity/price tolerance, price revision
  clauses, warranties, penalties, inspection/acceptance conditions and other
  contractual terms when present.
- notes_content: capture operational notes, special instructions, delivery
  hours, packaging instructions, order confirmation requests, certificates,
  quality requirements and other non-contractual comments.
- Do not duplicate the same full text in both fields. payment_terms should
  remain populated for the dedicated payment field; terms_conditions can
  contain the complete commercial clause.
- If a major value has no dedicated field, put it in
  unmapped_important_data as 'Label: Value'. The processor will append these
  entries to Sales Inbox Notes. Do not discard it.

LINE ITEM EXTRACTION
For every product/service row:
- item_code: prefer explicit Part Number / Part No. / Article / Artikel /
  Item Code / SKU / Material Number / Product Code. Never use quantity,
  UOM, row number or description as item_code.
- item_name: short product/service name.
- description: full item description, including dimensions, grade,
  specifications and product details.
- hsn_sac: HSN/SAC only when explicitly present.
- delivery_date: line-specific delivery/ship date if present.
- quantity: ordered quantity as a number. Preserve decimal quantities.
- uom: actual unit (pcs, each, kg, lot, pieces, Stück etc.). Do not confuse
  UOM with price unit.
- rate: unit rate as printed, interpreted with its price basis. If the price
  is per 100 or 1,000 units, preserve that basis in unmapped_important_data.
- discount_percent and discount: only if explicitly shown or unambiguously
  stated for that line.
- net_amount, tax, tax_amount and total_amount: extract the line-level
  amounts only. Keep printed totals unchanged.
- terms_conditions: extract only conditions specifically attached to this
  individual line item. Keep document-wide terms in SalesOrderData.terms_conditions.
- Item-specific drawing numbers, material composition, grade, certificates,
  inspection requirements, line number/position, remarks and other details
  that have no dedicated schema field must be returned in
  unmapped_important_data using 'Line N - Label: Value'. Do not lose them.
- Return every actual product and service line, including freight as a
  separate line when it is separately priced.
- Do not invent invoiced quantities, balance quantities, invoice status,
  parent IDs or Sales Inbox IDs. Leave system/tracking fields at defaults
  unless the PDF explicitly contains the relevant value.

ITEM MASTER REFERENCE
Use the supplied Item Master reference only to validate/match products.
Prefer exact item/part-code matches, then reliable name/description matches.
Do not invent an Item Master ID or claim a match based only on a vague
similarity. Never replace the PDF's original description with unrelated
catalog text. The existing reconciliation function handles record matching
and creation; your job is to extract accurate item identifiers and details.

FIELD PLACEMENT SUMMARY
- Dedicated SalesOrderData fields: populate them whenever the PDF supports
  the value.
- terms_conditions: commercial, payment, delivery and contractual clauses.
- notes_content: operational notes and special instructions.
- unmapped_important_data: important label/value pairs with no dedicated
  field. The main processor appends these to notes_content so information
  is not lost.
- Never put Wootzwork's company master/bank details into customer fields.
- Do not extract bank account numbers, SWIFT codes or bank details into
  customer information. They are not required for Sales Inbox customer
  identification.
"""



def extract_sales_order(extracted_text: str, item_master_context: str):
    openai_key = os.getenv("OPENAI_API_KEY")

    if not openai_key:
        raise RuntimeError("Missing environment variable: OPENAI_API_KEY")

    client = OpenAI(api_key=openai_key, timeout=60.0)

    user_prompt = (
        "SALES ORDER DOCUMENT\n"
        "========================================\n"
        f"{extracted_text}\n\n"
        "ITEM MASTER REFERENCE\n"
        "========================================\n"
        f"{item_master_context}\n"
    )
    

    try:
        completion = client.beta.chat.completions.parse(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format=SalesOrderData,
            timeout=60.0,
        )
    except Exception as e:
        raise RuntimeError(f"OpenAI extraction failed: {e}") from e

    if not completion.choices:
        raise RuntimeError("OpenAI returned no choices.")

    parsed_data = completion.choices[0].message.parsed
    if parsed_data is None:
        raise RuntimeError("OpenAI did not return parsed Sales Order data.")

    return parsed_data



    # def add_cors(response):
    #     response.headers["Access-Control-Allow-Origin"] = "*"
    #     response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    #     response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    #     return response



    # def error_response(message: str, status: int, **extra):
    #     body = {"success": False, "error": message}
    #     body.update(extra)
    #     response = jsonify(body)
    #     response.status_code = status
    #     return add_cors(response)



    # def read_input_file(request: Request):
    #     """Read a PDF upload or JSON/base64 payload."""
    #     files = request.files or {}
    #     if "file" in files:
    #         uploaded_file = files["file"]
    #         return uploaded_file.read(), uploaded_file.filename or ""

    #     req_data = request.get_json(silent=True)
    #     if not isinstance(req_data, dict):
    #         return None, ""

    #     file_name = req_data.get("file_name") or ""
    #     base64_data = req_data.get("file_data") or ""

    #     if not base64_data:
    #         return None, file_name

    #     if not isinstance(base64_data, str):
    #         raise ValueError("file_data must be a base64 string.")

    #     base64_data = re.sub(r"\s+", "", base64_data)

    #     if base64_data.startswith("data:"):
    #         prefix, separator, base64_data = base64_data.partition(",")
    #         if not separator or "base64" not in prefix.casefold():
    #             raise ValueError("PDF data URI must contain base64 data.")

    #     try:
    #         pdf_bytes = base64.b64decode(base64_data, validate=True)
    #     except (ValueError, binascii.Error) as e:
    #         raise ValueError(f"Invalid base64 PDF data: {e}") from e

    #     return pdf_bytes, file_name
def build_final_so_output(parsed_data: SalesOrderData) -> dict:
    """
    Build the payload passed to sales_inbox_updater.py.

    Important PDF values without a dedicated Creator field are preserved in
    notes_content as 'Label: Value' lines. Commercial/legal clauses are sent
    separately through terms_conditions.
    """
    header_fields = (
        "sales_order_no",
        "sales_order_date",
        "customer_name",
        "customer_email",
        "customer_phone",
        "reference_no",
        "reference_date",
        "project_name",
        "payment_type",
        "delivery_date",
        "bu_group",
        "notes_content",
        "terms_conditions",
        "gst_treatment",
        "gstin",
        "shipping_gstin",
        "place_of_supply",
        "currency",
        "currency_code",
        "payment_terms",
        "responsible_person",
        "sales_order",
        "billing_address",
        "shipping_address",
    )

    output = {
        name: getattr(parsed_data, name)
        for name in header_fields
    }

    # Preserve document type when there is no dedicated Sales Inbox field.
    note_lines = []
    if parsed_data.document_type:
        note_lines.append(f"Document Type: {parsed_data.document_type}")

    existing_notes = (parsed_data.notes_content or "").strip()
    if existing_notes:
        note_lines.append(existing_notes)

    # Add all important non-schema values as labelled lines.
    seen = set()
    for entry in parsed_data.unmapped_important_data or []:
        value = str(entry).strip()
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            note_lines.append(value)

    output["notes_content"] = "\\n".join(note_lines).strip()

    output["customer_address"] = parsed_data.customer_address.model_dump()
    output["so_lines"] = [
        line.model_dump() for line in parsed_data.so_lines
    ]
    return output


def is_wootzwork_company(company_name: str) -> bool:
    """Return True when a company name refers to Wootzwork (our own company)."""
    if not company_name:
        return False

    normalized = re.sub(r"[^a-z0-9]+", "", company_name.casefold())
    return (
        "wootzwork" in normalized
        or "wootzworklabs" in normalized
    )


def handler(job_request, context):
    try:
        logger.info("========================================")
        logger.info("ALLIANCE PRODUCT AI PROCESSOR - START")
        logger.info("========================================")

            # ============================================================
            # JOB PARAMETERS
            # ============================================================

        sales_inbox_id = job_request.get_job_param("sales_inbox_id")
        file_id = job_request.get_job_param("file_id")
        file_name = ""

        logger.info("Sales Inbox ID: %s", sales_inbox_id)
        logger.info("File ID: %s", file_id)
        logger.info("File Name: %s", file_name)

        if not sales_inbox_id:
            raise ValueError("Missing job parameter: sales_inbox_id")

        if not file_id:
            raise ValueError("Missing job parameter: file_id")

        # ============================================================
        # DOWNLOAD PDF FROM CATALYST FILE STORE
        # ============================================================

        logger.info("Downloading PDF from Catalyst File Store...")
        logger.info("========================================")
        logger.info("FILE STORE DOWNLOAD - START")
        logger.info("========================================")

        file_store_folder_id = "64647000000032024"

        logger.info(
            "File Store Folder ID: %s",
            file_store_folder_id
        )

        logger.info("File ID: %s", file_id)

        try:
            import zcatalyst_sdk

            logger.info(
                "Importing zcatalyst_sdk: SUCCESS"
            )

            logger.info(
                "Initializing Catalyst Python SDK..."
            )

            app = zcatalyst_sdk.initialize()

            logger.info(
                "Catalyst Python SDK initialized successfully"
            )

            logger.info(
                "Getting File Store service..."
            )

            filestore = app.filestore()

            logger.info(
                "File Store service obtained successfully"
            )

            logger.info(
                "Getting File Store folder: %s",
                file_store_folder_id
            )

            try:
                folder = filestore.folder(
                    file_store_folder_id
                )

                logger.info(
                    "File Store folder reference obtained successfully"
                )

            except Exception as folder_error:
                logger.error(
                    "FILE STORE FOLDER ERROR: %s",
                    repr(folder_error)
                )

                import traceback

                logger.error(
                    "FOLDER TRACEBACK:\n%s",
                    traceback.format_exc()
                )

                print(
                    "FILE STORE FOLDER ERROR:",
                    repr(folder_error)
                )

                raise

                # logger.info(
                #     "Checking File Store file details..."
                # )

                # file_details = folder.get_details(
                #     file_id
                # )

            logger.info(
                "========================================"
            )
            logger.info(
                "STARTING FILE DOWNLOAD"
            )
            logger.info(
                "========================================"
            )

            try:
                logger.info(
                    "Calling folder.download_file(%s)...",
                    file_id
                )

                pdf_bytes = folder.download_file(file_id)

                logger.info(
                    "folder.download_file() completed successfully"
                )

                logger.info(
                    "Downloaded object type: %s",
                    type(pdf_bytes).__name__
                )

                if pdf_bytes is None:
                    raise RuntimeError(
                        f"File Store returned None for file_id={file_id}"
                    )

                logger.info(
                    "Downloaded PDF size: %s bytes",
                    len(pdf_bytes)
                )

                if len(pdf_bytes) == 0:
                    raise RuntimeError(
                        f"File Store returned empty file for file_id={file_id}"
                    )

                logger.info(
                    "PDF downloaded successfully"
                )

            except Exception as download_error:
                import traceback

                logger.error(
                    "FILE STORE DOWNLOAD ERROR: %s",
                    repr(download_error)
                )

                logger.error(
                    "DOWNLOAD TRACEBACK:\n%s",
                    traceback.format_exc()
                )

                print(
                    "FILE STORE DOWNLOAD ERROR:",
                    repr(download_error)
                )

                raise

        except Exception as e:
            logger.exception(
                "FILE STORE DOWNLOAD FAILED"
            )

            print(
                "FILE STORE DOWNLOAD FAILED:",
                repr(e)
            )

            raise RuntimeError(
                f"File Store download failed for file_id={file_id}: {e}"
            ) from e



# INDENTATION CHECK BELLOW
            # ============================================================
            # VALIDATE PDF
            # ============================================================

        if len(pdf_bytes) > MAX_PDF_BYTES:
            raise ValueError("File size exceeds 10MB limit.")

        if file_name and not file_name.lower().endswith(".pdf"):
            raise ValueError("Provided file is not a PDF.")

        logger.info(
            "Processing PDF: %s",
            file_name or f"file_{file_id}.pdf"
        )

            # ============================================================
            # PDF TEXT EXTRACTION
            # ============================================================

        try:
            extracted_text = extract_text_from_pdf(pdf_bytes)
        except Exception as e:
            logger.exception("PDF extraction failed")
            raise RuntimeError(
                f"Unable to extract text from PDF: {e}"
            ) from e

        if not extracted_text.strip():
            raise RuntimeError("PDF contains no readable text.")

        if len(extracted_text) > MAX_PDF_TEXT_CHARS:
            logger.info(
                "PDF text truncated to %d characters.",
                MAX_PDF_TEXT_CHARS
            )
            extracted_text = extracted_text[:MAX_PDF_TEXT_CHARS]

        logger.info(
            "PDF text extracted successfully. Characters: %d",
            len(extracted_text)
        )

            # ============================================================
            # ITEM MASTER
            # ============================================================

        try:
            item_master = load_item_master()

            if not isinstance(item_master, list):
                raise RuntimeError(
                    "Item Master fetch returned an invalid record list."
                )
        except Exception as e:
            logger.exception("Item Master loading failed")
            raise RuntimeError(
                f"Item Master fetch failed: {type(e).__name__}: {e}"
            ) from e

        logger.info(
            "Item Master loaded successfully. Count: %d",
            len(item_master)
        )

            # ============================================================
            # ITEM MASTER CONTEXT
            # ============================================================

        try:
            item_master_context = build_item_master_context(
                records=item_master,
                document_text=extracted_text,
                max_candidates=25,
                max_context_chars=12000,
            )
        except Exception as e:
            logger.exception("Item Master context generation failed")
            raise RuntimeError(
                f"Failed to prepare Item Master data: {e}"
            ) from e

            # ============================================================
            # OPENAI SALES ORDER EXTRACTION
            # ============================================================

        try:
            parsed_data = extract_sales_order(
                extracted_text=extracted_text,
                item_master_context=item_master_context,
            )
        except Exception as e:
            logger.exception("OpenAI extraction failed")
            raise RuntimeError(
                f"OpenAI processing failed: {type(e).__name__}: {e}"
            ) from e

        logger.info("OpenAI Sales Order extraction completed.")

            # ============================================================
            # ITEM MASTER RECONCILIATION
            # ============================================================

        try:
            reconciliation_result = reconcile_so_items_with_item_master(
                so_lines=parsed_data.so_lines,
                item_master_records=item_master,
            )
        except Exception as e:
            logger.exception("Item Master reconciliation failed")
            raise RuntimeError(
                f"Item Master reconciliation failed: {e}"
            ) from e

        if not isinstance(reconciliation_result, dict):
            raise RuntimeError(
                "Item Master reconciliation returned an invalid response."
            )

        reconciliation = reconciliation_result.get("reconciliation", [])

        if not isinstance(reconciliation, list):
            raise RuntimeError(
                "Item Master reconciliation returned invalid results."
            )

        logger.info(
            "Item Master reconciliation completed. Rows: %d",
            len(reconciliation)
        )

            # ============================================================
            # FINAL SALES ORDER DATA
            # ============================================================

        logger.info(
            "Sales Inbox ID received from Job params: %s",
            sales_inbox_id
        )

        final_so_data = build_final_so_output(parsed_data)
        currency_code, currency_id = resolve_currency_id(
            parsed_data.currency_code, extracted_text
        )
        final_so_data["currency_code"] = currency_code
        final_so_data["currency_id"] = currency_id
        logger.info(
            "Sales Order currency: %s -> %s", currency_code, currency_id
        )

        # ============================================================
        # PAYMENT TERMS: MAP SUPPORTED VALUES TO THE DROPDOWN
        # ============================================================

        payment_mapping = map_payment_terms(
            parsed_data.payment_terms,
            final_so_data.get("notes_content", "")
        )
        mapped_payment_terms = payment_mapping.get("Payment_Terms")
        final_so_data["payment_terms"] = mapped_payment_terms or ""
        final_so_data["notes_content"] = payment_mapping.get(
            "Notes",
            final_so_data.get("notes_content", "")
        )

        if parsed_data.payment_terms and not mapped_payment_terms:
            logger.info(
                "Payment term '%s' is not a supported dropdown choice; "
                "preserved in Sales Inbox Notes.",
                parsed_data.payment_terms
            )

        # ============================================================
        # CUSTOMER: FIND OR CREATE
        # ============================================================

        customer_name = (final_so_data.get("customer_name") or "").strip()
        customer_email = (final_so_data.get("customer_email") or "").strip()
        customer_phone = (final_so_data.get("customer_phone") or "").strip()

        # Absolute protection: Wootzwork is our own company, never a customer.
        if is_wootzwork_company(customer_name):
            logger.warning(
                "AI selected Wootzwork as customer. Blocking customer creation. "
                "Please review customer identification in the PDF."
            )
            final_so_data["customer_name"] = ""
            final_so_data["customer_email"] = ""
            final_so_data["customer_phone"] = ""
        elif customer_name:
            try:
                customer_id = get_or_create_customer(
                    customer_name,
                    customer_email,
                    customer_phone
                )

                if customer_id:
                    final_so_data["customer_id"] = customer_id
                    logger.info(
                        "Customer found/created successfully. "
                        "Name=%s, ID=%s",
                        customer_name,
                        customer_id
                    )
                else:
                            logger.warning(
                        "Customer ID not returned for customer: %s",
                        customer_name
                    )
            except Exception:
                    logger.exception(
                    "Customer find/create failed for '%s'",
                    customer_name
                )
        else:
            logger.warning(
                "No reliable external customer company name was extracted. "
                "Skipping customer creation to avoid an incorrect/duplicate record."
            )

            # ============================================================
            # UPDATE SALES INBOX
            # ============================================================

        logger.info("Updating Sales Inbox ID: %s", sales_inbox_id)

        sales_inbox_result = process_sales_inbox_so(
            sales_inbox_id=str(sales_inbox_id).strip(),
            so_data=final_so_data,
            item_master_records=item_master,
            reconciliation_result=reconciliation_result,
        )

        if sales_inbox_result is None:
            raise RuntimeError(
                "process_sales_inbox_so() returned None. "
                "Check update_sales_inbox() return flow."
            )

        logger.info(
            "SALES INBOX UPDATE RESULT: %s",
            json.dumps(
                sales_inbox_result,
                ensure_ascii=True,
                default=str
            )
        )

        created_count = sum(
            1 for row in reconciliation if row.get("status") == "CREATED"
        )
        existing_count = sum(
            1 for row in reconciliation if row.get("status") == "EXISTS"
        )
        skipped_count = sum(
            1 for row in reconciliation if row.get("status") == "SKIPPED"
        )

        response_data = {
            "success": True,
            "pdf_file": file_name,
            "file_id": str(file_id),
            "sales_inbox_id": str(sales_inbox_id),
            "item_master_count": len(item_master),
            "item_master_reconciliation": {
                "total_so_lines": len(parsed_data.so_lines),
                "existing_items": existing_count,
                "created_items": created_count,
                "skipped_items": skipped_count,
                "details": reconciliation,
            },
            "so_data": final_so_data,
            "sales_inbox_result": sales_inbox_result,
        }

        logger.info("========================================")
        logger.info("ALLIANCE PRODUCT AI PROCESSOR - SUCCESS")
        logger.info("========================================")
        logger.info(
            "Final result: %s",
            json.dumps(
                response_data,
                ensure_ascii=True,
                default=str
            )
        )

        context.close_with_success()

    except Exception as e:
        logger.exception("========================================")
        logger.exception("ALLIANCE PRODUCT AI PROCESSOR - FAILED")
        logger.exception("Error: %s", e)
        logger.exception("========================================")

        context.close_with_failure()