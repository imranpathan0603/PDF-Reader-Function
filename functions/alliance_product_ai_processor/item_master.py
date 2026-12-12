import os
import json
import re

import time

import requests

# ============================================================

# ZOHO CONFIG

# ============================================================

ZOHO_ACCOUNTS_URL = os.getenv(

    "ZOHO_ACCOUNTS_URL",

    "https://accounts.zoho.in"

)

CREATOR_API_URL = os.getenv(

    "CREATOR_API_URL",

    "https://www.zohoapis.in"

).rstrip("/")

CREATOR_OWNER = os.getenv(

    "CREATOR_OWNER"

)

CREATOR_APP = os.getenv(

    "CREATOR_APP"

)

CREATOR_ITEM_REPORT = os.getenv(

    "CREATOR_ITEM_REPORT"

)

CREATOR_ENVIRONMENT = os.getenv(

    "CREATOR_ENVIRONMENT",

    "production"

)

# ============================================================

# OPTIONAL ACCESS TOKEN CACHE

# ============================================================

#

# Access tokens expire. We keep the generated token in memory

# while the Catalyst function container is alive.

#

# If the container restarts, a new access token is generated

# automatically from the refresh token.

#

_cached_access_token = None

_cached_access_token_expiry = 0

_cached_api_domain = None

# ============================================================

# GET ACCESS TOKEN

# ============================================================

def get_access_token():

    """

    Generate a fresh Zoho access token using the refresh token.

    Required environment variables:

        ZOHO_CLIENT_ID

        ZOHO_CLIENT_SECRET

        ZOHO_REFRESH_TOKEN

        """

    global _cached_access_token

    global _cached_access_token_expiry

    global _cached_api_domain

    # --------------------------------------------------------

    # Reuse cached token if still valid

    # --------------------------------------------------------

    current_time = time.time()

    if (

        _cached_access_token

        and current_time < (_cached_access_token_expiry - 60)

    ):

        return {

            "access_token": _cached_access_token,

            "api_domain": _cached_api_domain or CREATOR_API_URL

        }

    # --------------------------------------------------------

    # Read credentials

    # --------------------------------------------------------

    client_id = os.getenv(

        "ZOHO_CLIENT_ID"

    )

    client_secret = os.getenv(

        "ZOHO_CLIENT_SECRET"

    )

    refresh_token = os.getenv(

        "ZOHO_REFRESH_TOKEN"

    )

    if not client_id:

        raise RuntimeError(

            "Missing environment variable: ZOHO_CLIENT_ID"

        )

    if not client_secret:

        raise RuntimeError(

            "Missing environment variable: ZOHO_CLIENT_SECRET"

        )

    if not refresh_token:

        raise RuntimeError(

            "Missing environment variable: ZOHO_REFRESH_TOKEN"

        )

    # --------------------------------------------------------

    # Refresh token URL

    # --------------------------------------------------------

    token_url = (

        f"{ZOHO_ACCOUNTS_URL}/oauth/v2/token"

    )

    payload = {

        "refresh_token": refresh_token,

        "client_id": client_id,

        "client_secret": client_secret,

        "grant_type": "refresh_token"

    }

    # --------------------------------------------------------

    # Generate access token

    # --------------------------------------------------------

    try:

        response = requests.post(

            token_url,

            data=payload,

            timeout=30

        )

    except requests.RequestException as e:

        raise RuntimeError(

            f"Zoho OAuth request failed: {str(e)}"

        ) from e

    # --------------------------------------------------------

    # Validate response

    # --------------------------------------------------------

    if response.status_code != 200:

        raise RuntimeError(

            "Zoho OAuth failed. "

            f"HTTP {response.status_code}: "

            f"{response.text[:2000]}"

        )

    try:

        token_data = response.json()

    except ValueError:

        raise RuntimeError(

            "Zoho OAuth returned invalid JSON: "

            f"{response.text[:2000]}"

        )

    if not isinstance(token_data, dict):

        raise RuntimeError(

            "Zoho OAuth returned an invalid response structure."

        )

    # --------------------------------------------------------

    # Check OAuth error

    # --------------------------------------------------------

    if token_data.get("error"):

        raise RuntimeError(

            "Zoho OAuth error: "

            f"{token_data}"

        )

    access_token = token_data.get(

        "access_token"

    )

    if not access_token:

        raise RuntimeError(

            "Zoho OAuth did not return access_token. "

            f"Response: {token_data}"

        )

    # --------------------------------------------------------

    # Store token in memory

    # --------------------------------------------------------

    try:

        expires_in = int(token_data.get("expires_in", 3600))

    except (TypeError, ValueError) as e:

        raise RuntimeError(

            "Zoho OAuth returned an invalid expires_in value."

        ) from e

    if expires_in <= 0:

        raise RuntimeError(

            "Zoho OAuth returned a non-positive expires_in value."

        )

    api_domain = (

        token_data.get("api_domain")

        or CREATOR_API_URL

    )

    _cached_access_token = access_token

    _cached_access_token_expiry = (

        current_time + expires_in

    )

    _cached_api_domain = api_domain

    print(

        "Zoho access token generated successfully."

    )

    return {

        "access_token": access_token,

        "api_domain": api_domain

    }

# ============================================================

# FETCH ONE ITEM MASTER PAGE

# ============================================================

def fetch_item_master_page(

    access_token,

    api_domain,

    record_cursor=None,

    page_size=1000

):

    """Fetch one page from the Zoho Creator Item Master report."""

    if page_size <= 0:

        raise ValueError("page_size must be greater than 0.")

    if not CREATOR_OWNER or not CREATOR_APP or not CREATOR_ITEM_REPORT:

        raise RuntimeError(

            "CREATOR_OWNER, CREATOR_APP, and CREATOR_ITEM_REPORT must be configured."

        )



    api_base = (api_domain or CREATOR_API_URL).rstrip("/")

    url = (

        f"{api_base}/creator/v2.1/data/{CREATOR_OWNER}/"

        f"{CREATOR_APP}/report/{CREATOR_ITEM_REPORT}"

    )

    headers = {

        "Authorization": f"Zoho-oauthtoken {access_token}",

        "Accept": "application/json",

    }

    if CREATOR_ENVIRONMENT != "production":
        headers["environment"] = CREATOR_ENVIRONMENT
    if record_cursor:
        headers["record_cursor"] = record_cursor

    try:
        response = requests.get(
            url,
            headers=headers,
            params={"max_records": page_size, "field_config": "all"},
            timeout=30,
        )
    except requests.RequestException as e:
        raise RuntimeError(f"Creator API request failed: {e}") from e

    if response.status_code == 204:
        return [], None
    if response.status_code != 200:
        raise RuntimeError(
            f"Creator API returned HTTP {response.status_code}: "
            f"{response.text[:2000]}"
        )

    try:
        body = response.json()
    except ValueError as e:
        raise RuntimeError(
            f"Creator API returned invalid JSON: {response.text[:2000]}"
        ) from e
    if not isinstance(body, dict):
        raise RuntimeError("Creator API returned an invalid response structure.")
    if body.get("code") != 3000:
        raise RuntimeError(f"Creator API returned an error: {body}")

    records = body.get("data", [])
    if not isinstance(records, list) or any(
        not isinstance(record, dict) for record in records
    ):
        raise RuntimeError(
            "Creator API returned invalid 'data' structure; expected a list of records."
        )

    return records, response.headers.get("record_cursor")





        # ============================================================

        # FETCH ALL ITEM MASTER RECORDS

        # ============================================================

def fetch_item_master(

    max_pages=50,

    page_size=1000

):

    """Fetch all Item Master records, following Creator record cursors."""

    if not CREATOR_OWNER:

        raise RuntimeError(

            "Missing environment variable: CREATOR_OWNER"

        )

    if not CREATOR_APP:

        raise RuntimeError(

            "Missing environment variable: CREATOR_APP"

        )

    if not CREATOR_ITEM_REPORT:

        raise RuntimeError(

            "Missing environment variable: "

            "CREATOR_ITEM_REPORT"

        )

    if max_pages <= 0:

        raise ValueError("max_pages must be greater than 0.")

    if page_size <= 0:

        raise ValueError("page_size must be greater than 0.")



    token_data = get_access_token()

    access_token = token_data["access_token"]

    api_domain = token_data.get("api_domain")



    all_records = []

    record_cursor = None

    seen_cursors = set()



    for page_number in range(1, max_pages + 1):

        records, next_cursor = fetch_item_master_page(

            access_token=access_token,

            api_domain=api_domain,

            record_cursor=record_cursor,

            page_size=page_size,

        )

        print(f"Item Master page {page_number}: {len(records)} records")

        all_records.extend(records)



        if next_cursor is None or str(next_cursor).casefold() in ("", "null", "none"):
            break

        next_cursor = str(next_cursor)

        if next_cursor in seen_cursors or next_cursor == record_cursor:

            raise RuntimeError(

                "Creator API repeated a record cursor; pagination cannot continue."

            )

        seen_cursors.add(next_cursor)

        record_cursor = next_cursor

    else:

        raise RuntimeError(

            f"Creator API pagination exceeded the configured limit of {max_pages} pages."

        )



    print(f"TOTAL ITEM MASTER RECORDS: {len(all_records)}")

    return all_records


# ============================================================
# GENERIC CREATOR REPORT FETCHER & UOM RESOLVER
# ============================================================

def fetch_creator_report(report_name, max_pages=10, page_size=1000, criteria=None):
    """Fetch records from any Zoho Creator report using cached OAuth token."""
    if not CREATOR_OWNER or not CREATOR_APP or not report_name:
        raise RuntimeError(
            "CREATOR_OWNER, CREATOR_APP, and report_name are required."
        )

    token_data = get_access_token()
    access_token = token_data["access_token"]
    api_base = (token_data.get("api_domain") or CREATOR_API_URL).rstrip("/")
    url = f"{api_base}/creator/v2.1/data/{CREATOR_OWNER}/{CREATOR_APP}/report/{report_name}"

    all_records = []
    record_cursor = None
    seen_cursors = set()

    for _ in range(max_pages):
        headers = {
            "Authorization": f"Zoho-oauthtoken {access_token}",
            "Accept": "application/json",
        }
        if CREATOR_ENVIRONMENT != "production":
            headers["environment"] = CREATOR_ENVIRONMENT
        if record_cursor:
            headers["record_cursor"] = record_cursor

        params = {"max_records": page_size, "field_config": "all"}
        if criteria:
            params["criteria"] = criteria

        response = requests.get(url, headers=headers, params=params, timeout=30)

        if response.status_code == 204:
            break
        if response.status_code != 200:
            try:
                err_body = response.json()
            except ValueError:
                err_body = None
            if isinstance(err_body, dict) and err_body.get("code") == 9280:
                break
            raise RuntimeError(
                f"Creator report '{report_name}' HTTP {response.status_code}: {response.text[:2000]}"
            )

        body = response.json()
        if body.get("code") == 9280:
            break
        if body.get("code") != 3000:
            raise RuntimeError(f"Creator report '{report_name}' error: {body}")

        records = body.get("data", [])
        if isinstance(records, list):
            all_records.extend(r for r in records if isinstance(r, dict))

        next_cursor = response.headers.get("record_cursor")
        if next_cursor is None or str(next_cursor).casefold() in ("", "null", "none"):
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors or next_cursor == record_cursor:
            break
        seen_cursors.add(next_cursor)
        record_cursor = next_cursor

    return all_records


_UOM_ALIASES = {
    "pc": ["pcs", "pc", "piece", "pieces", "nos", "no", "ea", "each", "unit", "units", "stuck", "stueck"],
    "pcs": ["pcs", "pc", "piece", "pieces", "nos", "no", "ea", "each", "stuck", "stueck"],
    "piece": ["pcs", "pc", "piece", "pieces", "nos", "ea", "each"],
    "pieces": ["pcs", "pc", "piece", "pieces", "nos", "ea", "each"],
    "nos": ["nos", "no", "number", "numbers", "pcs", "ea", "each"],
    "no": ["nos", "no", "number", "pcs"],
    "each": ["each", "ea", "pcs", "nos", "pc"],
    "ea": ["ea", "each", "pcs", "nos", "pc"],
    "kg": ["kg", "kgs", "kilogram", "kilograms"],
    "kgs": ["kg", "kgs", "kilogram", "kilograms"],
    "gm": ["gm", "g", "gram", "grams"],
    "g": ["g", "gm", "gram", "grams"],
    "ltr": ["l", "ltr", "ltrs", "liter", "liters", "litre", "litres"],
    "l": ["l", "ltr", "liter", "litre"],
    "mtr": ["m", "mtr", "mtrs", "meter", "meters", "metre", "metres"],
    "m": ["m", "mtr", "meter", "metre"],
    "mm": ["mm", "millimeter", "millimetre"],
    "set": ["set", "sets"],
    "box": ["box", "boxes"],
    "lot": ["lot", "lots"],
    "pair": ["pair", "pairs", "prs"],
    "roll": ["roll", "rolls"],
    "pkt": ["pkt", "pack", "packet", "packets"],
}


def resolve_uom_id(uom_text, uom_records):
    """
    Resolve a PDF UOM string (e.g. 'pcs', 'NOS', 'kg') to Unit_of_Measurement.ID.
    Returns None if uom_text is empty or no matching UOM record exists.
    """
    raw = str(uom_text or "").strip()
    if not raw or not isinstance(uom_records, list):
        return None

    norm = re.sub(r"[^a-z0-9]+", "", raw.casefold())
    if not norm:
        return None

    candidates = [norm]
    for alias in _UOM_ALIASES.get(norm, []):
        alias_norm = re.sub(r"[^a-z0-9]+", "", alias.casefold())
        if alias_norm and alias_norm not in candidates:
            candidates.append(alias_norm)

    # First pass: exact Symbol or Name match on raw normalized value
    for rec in uom_records:
        if not isinstance(rec, dict):
            continue
        rec_id = str(rec.get("ID") or "").strip()
        if not rec_id:
            continue
        sym_norm = re.sub(r"[^a-z0-9]+", "", str(rec.get("Symbol") or "").casefold())
        name_norm = re.sub(r"[^a-z0-9]+", "", str(rec.get("Name") or "").casefold())
        if norm in (sym_norm, name_norm):
            return rec_id

    # Second pass: alias candidates
    for cand in candidates[1:]:
        for rec in uom_records:
            if not isinstance(rec, dict):
                continue
            rec_id = str(rec.get("ID") or "").strip()
            if not rec_id:
                continue
            sym_norm = re.sub(r"[^a-z0-9]+", "", str(rec.get("Symbol") or "").casefold())
            name_norm = re.sub(r"[^a-z0-9]+", "", str(rec.get("Name") or "").casefold())
            if cand in (sym_norm, name_norm):
                return rec_id

    return None


# ============================================================
# ITEM MASTER CREATE / COMPARE HELPERS
# ============================================================

CREATOR_ITEM_FORM = os.getenv("CREATOR_ITEM_FORM", "Item_Master")

ITEM_MASTER_CODE_FIELD = os.getenv("ITEM_MASTER_CODE_FIELD", "Item_ID")
ITEM_MASTER_NAME_FIELD = os.getenv("ITEM_MASTER_NAME_FIELD", "Item_Name")
ITEM_MASTER_ITEM_TYPE_FIELD = os.getenv("ITEM_MASTER_ITEM_TYPE_FIELD", "Item_Type")
ITEM_MASTER_MATERIAL_TYPE_FIELD = "Material_Type"
ITEM_MASTER_DESCRIPTION_FIELD = os.getenv("ITEM_MASTER_DESCRIPTION_FIELD", "Item_Description")
ITEM_MASTER_HSN_FIELD = os.getenv("ITEM_MASTER_HSN_FIELD", "HSN_SAC")
# Sales_Inbox1.Load_Item_Details4 reads Unit and Selling_Price from Item_Master.
ITEM_MASTER_UOM_FIELD = os.getenv("ITEM_MASTER_UOM_FIELD", "Unit")
ITEM_MASTER_RATE_FIELD = os.getenv("ITEM_MASTER_RATE_FIELD", "Selling_Price")

# Mandatory/default values for every Item Master record created from a PDF.
DEFAULT_ITEM_UNIT_ID = "444935000000070002"
DEFAULT_SELLING_ACCOUNT_ID = "444935000000079070"
DEFAULT_PURCHASE_ACCOUNT_ID = "444935000000079030"
DEFAULT_INTER_STATE_TAX_RATE_ID = "444935000000044018"
DEFAULT_INTRA_STATE_TAX_RATE_ID = "444935000000044008"

VALID_ITEM_TYPES = {"goods": "Goods", "service": "Service"}
VALID_MATERIAL_TYPES = {
    "rm": "RM",
    "consumables": "Consumables",
    "fg": "FG",
    "wip": "WIP",
    "service": "Service",
}


def _creator_value_to_text(value) -> str:
    """Convert Creator values, including lookup/list/dict values, to text."""
    if value is None:
        return ""

    if isinstance(value, (str, int, float, bool)):
        return str(value)

    if isinstance(value, dict):
        for key in (
            "display_value",
            "value",
            "zc_display_value",
            "name",
            "id",
            "ID",
        ):
            if key in value:
                text = _creator_value_to_text(value.get(key)).strip()
                if text:
                    return text
        return " ".join(
            text
            for child in value.values()
            if (text := _creator_value_to_text(child).strip())
        )

    if isinstance(value, (list, tuple)):
        return " ".join(
            text
            for child in value
            if (text := _creator_value_to_text(child).strip())
        )

    return str(value)


def normalize_item_value(value):
    """Normalize an item code/name for reliable comparison."""
    text = _creator_value_to_text(value).strip().casefold()
    return re.sub(r"[^a-z0-9]+", "", text)


def _get_record_field_value(record, field_names):
    """Get the first non-empty value from a Creator record."""
    if not isinstance(record, dict):
        return ""

    for field_name in field_names:
        if field_name not in record:
            continue

        value = _creator_value_to_text(record.get(field_name)).strip()

        if value:
            return value

    return ""


def get_item_master_code(record):
    """Extract Item_ID / Item Code from an Item_Master record."""
    return _get_record_field_value(
        record,
        [
            ITEM_MASTER_CODE_FIELD,
            "Item_ID",
            "Item ID",
            "Item_Code",
            "Item Code",
            "Part_Number",
            "Part Number",
            "SKU",
            "item_id",
            "item_code",
        ],
    )


def get_item_master_name(record):
    """Extract Item_Name from an Item_Master record."""
    return _get_record_field_value(
        record,
        [
            ITEM_MASTER_NAME_FIELD,
            "Item_Name",
            "Item Name",
            "Name",
            "item_name",
            "name",
        ],
    )


def find_item_master_match(
    item_code,
    item_name,
    item_master_records,
    item_type="item",
    sku="00"
):
    """
    Compare an SO line with Item_Master records.

    Priority:
        1. Item_ID (normalized)
        2. Item_Name (normalized)
    """
    normalized_code = normalize_item_value(item_code)
    normalized_name = normalize_item_value(item_name)

    if normalized_code:
        for record in item_master_records:
            existing_code = get_item_master_code(record)
            if existing_code and normalize_item_value(existing_code) == normalized_code:
                return record

    if normalized_name:
        for record in item_master_records:
            existing_name = get_item_master_name(record)
            if existing_name and normalize_item_value(existing_name) == normalized_name:
                return record

    return None


def _extract_created_record(body):
    """Normalize common Creator Add Record response structures."""
    if not isinstance(body, dict):
        return {}

    data = body.get("data")
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]

    result = body.get("result")

    if isinstance(result, dict):
        return result

    if isinstance(result, list) and result:
        first = result[0]
        if isinstance(first, dict):
            nested = first.get("data")
            if isinstance(nested, dict):
                return nested
            return first
    return {}


def create_item_master_record(item_data):
    """
    Create a missing Item_Master record in Zoho Creator.

    - Only PDF-extracted values are assigned; missing fields are omitted (left empty).
    - Creator form workflows and validations run normally.
    """
    if not isinstance(item_data, dict):
        raise ValueError("item_data must be a dictionary.")

    if not CREATOR_OWNER:
        raise RuntimeError("Missing environment variable: CREATOR_OWNER")

    if not CREATOR_APP:
        raise RuntimeError("Missing environment variable: CREATOR_APP")

    if not CREATOR_ITEM_FORM:
        raise RuntimeError("Missing environment variable: CREATOR_ITEM_FORM")

    item_code = str(item_data.get("item_code") or "").strip()
    item_name = str(item_data.get("item_name") or "").strip()
    description = str(item_data.get("description") or "").strip()
    hsn_sac = str(item_data.get("hsn_sac") or "").strip()
    raw_item_type = str(item_data.get("item_type") or "").strip()
    raw_material_type = str(item_data.get("material_type") or "").strip()
    rate = item_data.get("rate")

    if not item_name:
        raise ValueError(
            "Cannot create Item Master record because Item_Name is mandatory "
            "and was not extracted from the PDF."
        )

    token_data = get_access_token()
    access_token = token_data["access_token"]
    api_domain = token_data.get("api_domain") or CREATOR_API_URL
    api_base = api_domain.rstrip("/")

    url = (
        f"{api_base}/creator/v2.1/data/"
        f"{CREATOR_OWNER}/{CREATOR_APP}/form/"
        f"{CREATOR_ITEM_FORM}"
    )

    record = {}

    # Item_ID must remain empty; do not map any PDF value into this field.
    # Item_Name is mandatory for every new Item Master record.
    record[ITEM_MASTER_NAME_FIELD] = item_name

    # All PDF-created item records must use Goods, regardless of PDF item type.
    record[ITEM_MASTER_ITEM_TYPE_FIELD] = "Goods"

    # Optional picklist: Material_Type
    normalized_material = VALID_MATERIAL_TYPES.get(raw_material_type.casefold())
    if normalized_material:
        record[ITEM_MASTER_MATERIAL_TYPE_FIELD] = normalized_material

    if description:
        record[ITEM_MASTER_DESCRIPTION_FIELD] = description

    if hsn_sac:
        record[ITEM_MASTER_HSN_FIELD] = hsn_sac

    # Unit is mandatory: use the PDF-mapped Creator UOM lookup ID, or default.
    uom_id = item_data.get("uom_id") or item_data.get("purchase_unit_id")
    record[ITEM_MASTER_UOM_FIELD] = str(uom_id or DEFAULT_ITEM_UNIT_ID)

    # Required Item Master defaults for every PDF-created item.
    record["Sellable"] = True
    record["Purchaseable"] = True
    record["Selling_Account"] = DEFAULT_SELLING_ACCOUNT_ID
    record["Purchase_Account"] = DEFAULT_PURCHASE_ACCOUNT_ID
    # Default tax-rate lookup records for every PDF-created Item Master.
    record["Inter_State_Tax_Rate"] = DEFAULT_INTER_STATE_TAX_RATE_ID
    record["Intra_State_Tax_Rate"] = DEFAULT_INTRA_STATE_TAX_RATE_ID

    # Selling_Price: assign only if a rate was actually extracted from the PDF.
    if rate not in ("", None):
        try:
            rate_val = float(rate)
            if rate_val > 0:
                record[ITEM_MASTER_RATE_FIELD] = rate_val
        except (TypeError, ValueError):
            print(f"WARNING: Invalid selling price {rate!r}; omitting Selling_Price.")

    record["From_PDF"] = True
    record["Is_Restrict_Validation"] = True

    # Do not pass skip_workflow: Creator workflows and validations must run.
    payload = {"data": record}
    headers = {
        "Authorization": f"Zoho-oauthtoken {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if CREATOR_ENVIRONMENT != "production":
        headers["environment"] = CREATOR_ENVIRONMENT

    print(
        "Creating missing Item Master:",
        json.dumps(record, ensure_ascii=True, default=str),
    )
    try:
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=30,
        )
    except requests.RequestException as e:
        raise RuntimeError(
            f"Creator Item Master create request failed: {e}"
        ) from e

    if response.status_code not in (200, 201):
        raise RuntimeError(
            "Creator Item Master create failed. "
            f"HTTP {response.status_code}: {response.text[:3000]}"
        )

    try:
        body = response.json()
    except ValueError as e:
        raise RuntimeError(
            "Creator Item Master create returned invalid JSON: "
            f"{response.text[:3000]}"
        ) from e

    if not isinstance(body, dict):
        raise RuntimeError(
            "Creator Item Master create returned an invalid response."
        )
    if body.get("code") not in (None, 3000):
        raise RuntimeError(f"Creator Item Master creation failed: {body}")

    created_record = _extract_created_record(body)
    print(
        "Item Master created successfully:",
        json.dumps(body, ensure_ascii=True, default=str),
    )
    return {
        "response": body,
        "record": created_record,
    }


def reconcile_so_items_with_item_master(
    so_lines,
    item_master_records,
    uom_records=None,
):
    """
    Compare every extracted SO line with Item Master.

    Existing item -> no creation.
    Missing item -> create using available PDF data (skipping Creator validations).
    Missing code -> compare by Item Name.
    Missing code + name -> skip.

    Newly created items are added to the local cache to prevent
    duplicate creation within the same PDF.
    """
    if not isinstance(so_lines, list):
        raise ValueError("so_lines must be a list.")

    if not isinstance(item_master_records, list):
        raise ValueError("item_master_records must be a list.")

    reconciliation = []

    for index, line in enumerate(so_lines, start=1):
        if hasattr(line, "model_dump"):
            line_data = line.model_dump()
        elif isinstance(line, dict):
            line_data = dict(line)
        else:
            print(f"Skipping invalid SO line {index}")
            reconciliation.append({
                "line_number": index,
                "status": "SKIPPED",
                "reason": "Invalid SO line structure.",
            })
            continue

        item_code = str(line_data.get("item_code") or "").strip()
        item_name = str(line_data.get("item_name") or "").strip()

        # Only use a UOM lookup ID that exists in the fetched Creator UOM report.
        # If the extracted ID is invalid, resolve from the PDF UOM text instead.
        if isinstance(uom_records, list) and uom_records:
            valid_uom_ids = {
                str(rec.get("ID") or "").strip()
                for rec in uom_records
                if isinstance(rec, dict) and rec.get("ID") not in (None, "")
            }
            supplied_uom_id = str(
                line_data.get("uom_id") or line_data.get("purchase_unit_id") or ""
            ).strip()
            if supplied_uom_id not in valid_uom_ids:
                line_data.pop("uom_id", None)
                line_data.pop("purchase_unit_id", None)
                resolved_uom_id = resolve_uom_id(line_data.get("uom"), uom_records)
                if resolved_uom_id:
                    line_data["uom_id"] = resolved_uom_id

        existing_record = find_item_master_match(
            item_code=item_code,
            item_name=item_name,
            item_master_records=item_master_records,
        )

        if existing_record:
            reconciliation.append({
                "line_number": index,
                "status": "EXISTS",
                "item_code": item_code,
                "item_name": item_name,
                "uom_id": line_data.get("uom_id"),
                "item_master": existing_record,
            })
            print(
                f"SO line {index}: Item Master exists. "
                f"Code={item_code}, Name={item_name}"
            )
            continue

        if not item_name:
            reconciliation.append({
                "line_number": index,
                "status": "SKIPPED",
                "reason": "Item_Name is mandatory and was not extracted from PDF; Item Master was not created.",
                "item_code": "",
                "item_name": "",
                "uom_id": line_data.get("uom_id"),
            })
            print(
                f"SO line {index}: skipped because "
                "item_code and item_name are both empty."
            )
            continue

        print(
            f"SO line {index}: Item Master not found. "
            f"Creating Code={item_code}, Name={item_name}"
        )

        created_result = create_item_master_record(line_data)
        if not isinstance(created_result, dict):
            raise RuntimeError(
                "create_item_master_record returned an invalid response."
            )

        created_record = created_result.get("record", {})
        local_created_record = dict(
            created_record if isinstance(created_record, dict) else {}
        )

        # Item_ID intentionally remains empty; only Item_Name is populated.
        local_created_record.pop(ITEM_MASTER_CODE_FIELD, None)
        local_created_record[ITEM_MASTER_NAME_FIELD] = item_name
        local_created_record[ITEM_MASTER_ITEM_TYPE_FIELD] = "Goods"
        local_created_record["Sellable"] = True
        local_created_record["Purchasable"] = True
        local_created_record["Selling_Account"] = DEFAULT_SELLING_ACCOUNT_ID
        local_created_record["Purchase_Account"] = DEFAULT_PURCHASE_ACCOUNT_ID
        local_created_record["Inter_State_Tax_Rate"] = DEFAULT_INTER_STATE_TAX_RATE_ID
        local_created_record["Intra_State_Tax_Rate"] = DEFAULT_INTRA_STATE_TAX_RATE_ID

        description = str(line_data.get("description") or "").strip()
        if description:
            local_created_record[ITEM_MASTER_DESCRIPTION_FIELD] = description

        hsn_sac = str(line_data.get("hsn_sac") or "").strip()
        if hsn_sac:
            local_created_record[ITEM_MASTER_HSN_FIELD] = hsn_sac

        uom_id = line_data.get("uom_id") or line_data.get("purchase_unit_id") or DEFAULT_ITEM_UNIT_ID
        local_created_record[ITEM_MASTER_UOM_FIELD] = str(uom_id)

        rate = line_data.get("rate")
        if rate not in ("", None):
            try:
                if float(rate) > 0:
                    local_created_record[ITEM_MASTER_RATE_FIELD] = float(rate)
            except (TypeError, ValueError):
                pass

        item_master_records.append(local_created_record)

        reconciliation.append({
            "line_number": index,
            "status": "CREATED",
            "item_code": item_code,
            "item_name": item_name,
            "uom_id": line_data.get("uom_id"),
            "item_master": local_created_record,
        })

        print(
            f"SO line {index}: Item Master created successfully. "
            f"Code={item_code}, Name={item_name}"
        )

    return {
        "so_lines": so_lines,
        "reconciliation": reconciliation,
        "item_master_records": item_master_records,
    }