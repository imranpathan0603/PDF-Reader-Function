import logging
import re

logger = logging.getLogger(__name__)

# Fallback ISO currency code -> Zoho Creator Currency record ID
CURRENCY_ID_MAP = {
    "AED": "444935000000276024",
    "AUD": "444935000000276022",
    "BND": "444935000000276020",
    "CAD": "444935000000276018",
    "CNY": "444935000000276016",
    "EUR": "444935000000276014",
    "GBP": "444935000000276012",
    "INR": "444935000000276010",
    "JPY": "444935000000276008",
    "SAR": "444935000000276006",
    "USD": "444935000000276004",
    "ZAR": "444935000000276002",
}

# Currency names and aliases
_ALIASES = {
    "RS": "INR",
    "RS.": "INR",
    "RUPEE": "INR",
    "RUPEES": "INR",
    "INDIAN RUPEE": "INR",
    "INDIAN RUPEES": "INR",
    "₹": "INR",
    "US$": "USD",
    "DOLLAR": "USD",
    "US DOLLAR": "USD",
    "US DOLLARS": "USD",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
    "£": "GBP",
    "POUND": "GBP",
    "POUNDS": "GBP",
    "STERLING": "GBP",
    "DIRHAM": "AED",
    "DIRHAMS": "AED",
    "RIYAL": "SAR",
    "SR": "SAR",
    "RMB": "CNY",
    "RENMINBI": "CNY",
    "YUAN": "CNY",
    "YEN": "JPY",
    "RAND": "ZAR",
    "A$": "AUD",
    "C$": "CAD",
    "B$": "BND",
}

# Currency markers used for PDF text detection
_SYMBOL_PATTERNS = {
    "INR": r"₹|\bRs\.?\s?\d|\bINR\b",
    "USD": r"US\$|\bUSD\b",
    "EUR": r"€|\bEUR\b",
    "GBP": r"£|\bGBP\b",
    "AED": r"\bAED\b",
    "SAR": r"\bSAR\b",
    "CNY": r"\bCNY\b|\bRMB\b",
    "JPY": r"\bJPY\b",
    "AUD": r"\bAUD\b|A\$",
    "CAD": r"\bCAD\b|C\$",
    "BND": r"\bBND\b|B\$",
    "ZAR": r"\bZAR\b",
}


def normalize_currency_code(value, known_codes=None) -> str:
    """
    Normalize currency values into ISO currency codes.

    Returns "" when no known currency code can be identified.
    """
    text = str(value or "").strip().upper()
    if not text:
        return ""

    valid_codes = set(known_codes or CURRENCY_ID_MAP.keys())

    if text in valid_codes:
        return text

    for token in re.findall(r"\b[A-Z]{3}\b", text):
        if token in valid_codes:
            return token

    for alias, code in sorted(
        _ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        if alias.isalnum():
            matched = re.search(rf"\b{re.escape(alias)}\b", text)
        else:
            matched = alias in text

        if matched and code in valid_codes:
            return code

    return ""


def detect_currency_from_text(document_text: str) -> str:
    """
    Detect currency from PDF text using explicit currency markers.
    Returns "" if no currency markers appear in the document.
    """
    text = document_text or ""
    best_code = ""
    best_count = 0

    for code, pattern in _SYMBOL_PATTERNS.items():
        count = len(re.findall(pattern, text, flags=re.IGNORECASE))
        if count > best_count:
            best_code = code
            best_count = count

    return best_code


def _build_dynamic_currency_map(creator_currencies):
    """Build {ISO_CODE: record_id} from Creator All_Currency report records."""
    mapping = {}
    if not isinstance(creator_currencies, list):
        return mapping

    for rec in creator_currencies:
        if not isinstance(rec, dict):
            continue
        code = str(rec.get("Currency_Code") or "").strip().upper()
        rec_id = str(rec.get("ID") or "").strip()
        if code and rec_id:
            mapping[code] = rec_id
    return mapping


def resolve_currency_id(llm_currency="", document_text="", creator_currencies=None):
    """
    Resolve currency code and Zoho Creator Currency record ID.

    Priority:
        1. LLM extracted currency
        2. Explicit currency markers in PDF text
        3. None ("", None) — never fabricate a default currency if absent in PDF.

    Returns:
        (currency_code, currency_id)
    """
    dynamic_map = _build_dynamic_currency_map(creator_currencies)
    combined_map = {**CURRENCY_ID_MAP, **dynamic_map}

    code = normalize_currency_code(llm_currency, known_codes=combined_map.keys())
    source = "LLM"

    if not code:
        code = detect_currency_from_text(document_text)
        source = "PDF text scan"

    if not code or code not in combined_map:
        logger.info("Currency not detected in PDF; leaving Currency empty.")
        return "", None

    currency_id = combined_map.get(code)
    logger.info("Currency resolved: %s (%s) -> %s", code, source, currency_id)
    return code, currency_id
