import os
import re
import requests

# Reuse the cached access token already created for Item Master.
from item_master import get_access_token


# ============================================================
# ZOHO CREATOR CONFIGURATION
# ============================================================

CREATOR_API_URL = os.getenv(
    "CREATOR_API_URL",
    "https://www.zohoapis.in"
).rstrip("/")

CREATOR_OWNER = os.getenv("CREATOR_OWNER")
CREATOR_APP = os.getenv("CREATOR_APP")

CREATOR_ENVIRONMENT = os.getenv(
    "CREATOR_ENVIRONMENT",
    "production"
)


# ============================================================
# CUSTOMER CONFIGURATION
# ============================================================

CUSTOMER_FORM = os.getenv("CUSTOMER_FORM", "Contacts")
CUSTOMER_REPORT = os.getenv("CUSTOMER_REPORT", "All_Contacts")

CUSTOMER_NAME_FIELD = "Company_Name"
CONTACT_TYPE_FIELD = "Contact_Type"
CONTACT_TYPE_VALUE = "Customer"

VALID_PAYMENT_TERMS = {
    "net 15": "Net 15",
    "net 30": "Net 30",
    "net 45": "Net 45",
    "net 60": "Net 60",
}


# ============================================================
# VALIDATE CONFIGURATION
# ============================================================

def validate_config():
    required = {
        "CREATOR_OWNER": CREATOR_OWNER,
        "CREATOR_APP": CREATOR_APP,
        "CUSTOMER_FORM": CUSTOMER_FORM,
        "CUSTOMER_REPORT": CUSTOMER_REPORT,
    }

    missing = [key for key, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            "Missing required environment variables: " + ", ".join(missing)
        )


# ============================================================
# EXTRACT CREATOR RECORD ID
# ============================================================

def _extract_record_id(record):
    """Extract Creator record ID from different response structures."""
    if record is None:
        return None

    if isinstance(record, (str, int, float)):
        value = str(record).strip()
        return value if value else None

    if isinstance(record, dict):
        for key in ("ID", "id", "Record_ID", "record_id", "recordId", "recordID"):
            value = record.get(key)
            if value not in ("", None):
                if isinstance(value, dict):
                    nested = _extract_record_id(value)
                    if nested:
                        return nested
                else:
                    return str(value)

        for key in ("data", "details", "response", "result", "record", "record_details"):
            value = record.get(key)
            if value not in ("", None):
                found = _extract_record_id(value)
                if found:
                    return found

        for value in record.values():
            if isinstance(value, (dict, list)):
                found = _extract_record_id(value)
                if found:
                    return found

        return None

    if isinstance(record, list):
        for item in record:
            found = _extract_record_id(item)
            if found:
                return found

    return None


def normalize_phone(phone):
    """
    Convert PDF phone numbers into a Creator-compatible format.
    Keeps the leading + and digits only.
    """
    phone = str(phone or "").strip()
    if not phone:
        return ""

    if phone.startswith("+"):
        return "+" + re.sub(r"\D", "", phone[1:])

    return re.sub(r"\D", "", phone)


def _clean_address_dict(address):
    """
    Convert a structured or text address into Creator address subfield map.
    Uses Creator's exact subfield key `postal_Code`.
    Returns None when all subfields are empty.
    """
    if not address:
        return None

    if isinstance(address, dict):
        mapped = {
            "address_line_1": str(address.get("address_line_1") or "").strip(),
            "address_line_2": str(address.get("address_line_2") or "").strip(),
            "district_city": str(address.get("district_city") or address.get("city") or "").strip(),
            "state_province": str(address.get("state_province") or address.get("state") or "").strip(),
            "postal_Code": str(address.get("postal_Code") or address.get("postal_code") or "").strip(),
            "country": str(address.get("country") or "").strip(),
        }
        cleaned = {k: v for k, v in mapped.items() if v}
        return cleaned or None

    lines = [line.strip() for line in str(address).splitlines() if line.strip()]
    if not lines:
        return None

    cleaned = {"address_line_1": lines[0]}
    if len(lines) > 1:
        cleaned["address_line_2"] = lines[1]
    return cleaned


def _is_no_records_response(response):
    """True when Creator reports 'No records found' (code 9280)."""
    try:
        body = response.json()
    except ValueError:
        return False

    return isinstance(body, dict) and body.get("code") == 9280


# ============================================================
# FIND CUSTOMER
# ============================================================

def find_customer(customer_name="", customer_phone="", customer_email=""):
    """
    Find an existing Customer (Contact_Type == "Customer") in Zoho Creator.

    Search priority:
    1. Company_Name
    2. Email
    3. Phone
    """
    validate_config()

    token_data = get_access_token()
    access_token = token_data.get("access_token")
    if not access_token:
        raise RuntimeError("Access token missing.")

    api_domain = token_data.get("api_domain") or CREATOR_API_URL

    url = (
        f"{api_domain.rstrip('/')}"
        f"/creator/v2.1/data/"
        f"{CREATOR_OWNER}/"
        f"{CREATOR_APP}/"
        f"report/"
        f"{CUSTOMER_REPORT}"
    )

    headers = {
        "Authorization": f"Zoho-oauthtoken {access_token}",
        "Accept": "application/json",
    }
    if CREATOR_ENVIRONMENT != "production":
        headers["environment"] = CREATOR_ENVIRONMENT

    customer_name = str(customer_name or "").strip()
    customer_phone = normalize_phone(customer_phone)
    customer_email = str(customer_email or "").strip().lower()

    search_list = []
    if customer_name:
        search_list.append((CUSTOMER_NAME_FIELD, customer_name, "Customer Name"))
    if customer_email:
        search_list.append(("Email", customer_email, "Customer Email"))
    if customer_phone:
        search_list.append(("Phone", customer_phone, "Customer Phone"))

    if not search_list:
        print("No customer search value available.")
        return None

    for field_name, field_value, search_label in search_list:
        escaped_value = (
            str(field_value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
        )
        criteria = (
            f'({CONTACT_TYPE_FIELD} == "{CONTACT_TYPE_VALUE}" '
            f'&& {field_name} == "{escaped_value}")'
        )

        print("==============================================")
        print("SEARCHING CUSTOMER")
        print("==============================================")
        print("Search Type:", search_label)
        print("Search Value:", field_value)
        print("Customer Search URL:", url)
        print("Customer Criteria:", criteria)

        try:
            response = requests.get(
                url,
                headers=headers,
                params={"criteria": criteria},
                timeout=60,
            )
        except requests.RequestException as e:
            raise RuntimeError(
                f"Customer search request failed using {search_label}: {e}"
            ) from e

        print("Customer Search Status:", response.status_code)
        print("Customer Search Response:", response.text)

        if response.status_code != 200:
            if _is_no_records_response(response):
                print(f"No customer found using {search_label}: {field_value}")
                continue
            raise RuntimeError(
                f"Customer search failed using {search_label}: " + response.text
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "Customer search returned invalid JSON: " + response.text
            ) from exc

        if data.get("code") == 9280:
            continue

        records = data.get("data", [])
        if not records:
            print(f"No customer found using {search_label}: {field_value}")
            continue

        customer_record = records[0]
        print("==============================================")
        print("EXISTING CUSTOMER FOUND")
        print("==============================================")
        print("Matched Using:", search_label)
        print("Customer Record:", customer_record)

        customer_id = _extract_record_id(customer_record)
        if customer_id:
            print(f"Existing Customer ID: {customer_id}")
            return customer_id

        print("Customer record found, but Customer ID could not be extracted.")

    print("No existing customer found by name, email, or phone.")
    return None


# ============================================================
# CREATE CUSTOMER
# ============================================================

def create_customer(customer_name, customer_email, customer_phone, customer_data=None):
    """
    Create a Customer record in Contacts using only available PDF values.
    Missing values are omitted rather than assigned defaults/empty strings.
    Customer Name is mandatory; Email is optional. Creator workflows run normally.
    """
    customer_name = str(customer_name or "").strip()
    customer_email = str(customer_email or "").strip().lower()
    customer_phone = normalize_phone(customer_phone)
    extra = customer_data if isinstance(customer_data, dict) else {}

    if not customer_name:
        raise ValueError("Customer Name is mandatory for PDF customer creation.")

    validate_config()

    token_data = get_access_token()
    access_token = token_data.get("access_token")
    if not access_token:
        raise RuntimeError("Access token missing.")

    api_domain = token_data.get("api_domain") or CREATOR_API_URL

    url = (
        f"{api_domain.rstrip('/')}"
        f"/creator/v2.1/data/"
        f"{CREATOR_OWNER}/"
        f"{CREATOR_APP}/"
        f"form/"
        f"{CUSTOMER_FORM}"
    )

    headers = {
        "Authorization": f"Zoho-oauthtoken {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if CREATOR_ENVIRONMENT != "production":
        headers["environment"] = CREATOR_ENVIRONMENT

    record = {
        CUSTOMER_NAME_FIELD: customer_name,
        CONTACT_TYPE_FIELD: CONTACT_TYPE_VALUE,
        "Customer_Type":"Business",
        "Is_Restrict_Validation":True,
        "From_PDF": True,
    }

    if customer_email:
        record["Email"] = customer_email
    if customer_phone:
        record["Phone"] = customer_phone

    gstin = str(extra.get("gstin") or "").strip().upper()
    if gstin:
        record["GSTIN"] = gstin
        if len(gstin) == 15:
            record["PAN"] = gstin[2:12]

    shipping_gstin = str(extra.get("shipping_gstin") or "").strip().upper()
    if shipping_gstin:
        record["Shipping_GSTIN"] = shipping_gstin

    raw_payment_terms = str(extra.get("payment_terms") or "").strip()
    if raw_payment_terms:
        norm_pt = " ".join(raw_payment_terms.casefold().split())
        if norm_pt in VALID_PAYMENT_TERMS:
            record["Payment_Terms"] = VALID_PAYMENT_TERMS[norm_pt]

    # Currency is mandatory: preserve a PDF/address-resolved currency ID,
    # otherwise use the configured default Creator Currency lookup ID.
    currency_id = extra.get("currency_id") or "444935000000276010"
    record["Currency"] = str(currency_id)

    for creator_field, key in (
        ("GST_Treatment", "gst_treatment_id"),
        ("Place_of_Supply", "place_of_supply_id"),
    ):
        val = extra.get(key)
        if val not in ("", None):
            record[creator_field] = str(val)

    billing_addr = _clean_address_dict(
        extra.get("billing_address") or extra.get("customer_address")
    )
    if billing_addr:
        record["Billing_Address"] = billing_addr

    shipping_addr = _clean_address_dict(extra.get("shipping_address"))
    if shipping_addr:
        record["Shipping_Address"] = shipping_addr

    # Do not pass skip_workflow: Creator workflows and validations must run.
    payload = {"data": record}

    print("==============================================")
    print("CREATING CUSTOMER")
    print("==============================================")
    print("Customer Name:", customer_name)
    print("Customer Create URL:", url)
    print("Customer Create Payload:", payload)

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=60,
    )

    print("Customer Create Status:", response.status_code)
    print("Customer Create Response:", response.text)

    if response.status_code not in (200, 201):
        raise RuntimeError("Customer creation failed: " + response.text)

    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError(
            "Customer creation returned invalid JSON: " + response.text
        ) from exc

    if not isinstance(data, dict) or data.get("code") not in (None, 3000):
        raise RuntimeError(f"Customer creation rejected by Creator: {data}")

    print("Customer Create Parsed JSON:", data)

    customer_id = _extract_record_id(data)
    if customer_id:
        print("Customer created successfully. Customer ID:", customer_id)
        return customer_id

    created_data = data.get("data")
    if isinstance(created_data, dict):
        customer_id = _extract_record_id(created_data)
        if customer_id:
            print("Customer ID extracted from data:", customer_id)
            return customer_id

    print("ERROR: Customer was created, but Customer ID was not found in response.")
    return None


def get_or_create_customer(customer_name, customer_email, customer_phone, customer_data=None):
    """
    Find existing customer before creating a new one.

    Search priority:
    1. Company Name
    2. Email
    3. Phone
    4. Create new customer
    """
    customer_name = str(customer_name or "").strip()
    customer_email = str(customer_email or "").strip().lower()
    customer_phone = normalize_phone(customer_phone)

    if not customer_name and not customer_phone and not customer_email:
        print(
            "No customer name, phone, or email available. "
            "Skipping customer processing."
        )
        return None

    print("==============================================")
    print("CUSTOMER PROCESSING")
    print("==============================================")
    print("Customer Name:", customer_name)
    print("Customer Phone:", customer_phone)
    print("Customer Email:", customer_email)

    customer_id = find_customer(
        customer_name=customer_name,
        customer_phone=customer_phone,
        customer_email=customer_email,
    )

    if customer_id:
        print("==============================================")
        print("EXISTING CUSTOMER WILL BE USED")
        print(f"Customer Name: {customer_name}")
        print(f"Customer ID: {customer_id}")
        print("==============================================")
        return customer_id

    if not customer_name:
        print("No customer_name extracted; skipping Contacts creation.")
        return None

    print(
        f"Customer not found by name, email, or phone. "
        f"Creating new customer: {customer_name}"
    )

    customer_id = create_customer(
        customer_name,
        customer_email,
        customer_phone,
        customer_data=customer_data,
    )

    if customer_id:
        print(f"Customer created successfully: {customer_name} -> {customer_id}")
        return customer_id

    raise RuntimeError(
        "Customer was not found and creation did not return "
        f"a Customer ID: {customer_name}"
    )
