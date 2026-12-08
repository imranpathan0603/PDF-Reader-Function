
import logging
import re

logger = logging.getLogger(__name__)

DEFAULT_CURRENCY_CODE = "INR"

# ISO currency code -> Zoho Creator currency record ID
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
    "₹": "INR",
    "US$": "USD",
    "DOLLAR": "USD",
    "€": "EUR",
    "EURO": "EUR",
    "£": "GBP",
    "POUND": "GBP",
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


def normalize_currency_code(value) -> str:
    """
    Normalize currency values into ISO currency codes.

    Examples:
        INR -> INR
        usd -> USD
        Indian Rupee -> INR
        USD - US Dollar -> USD
        Rs. -> INR
        """

    text = str(value or "").strip().upper()

    if not text:
        return ""

    # Direct ISO code match
    if text in CURRENCY_ID_MAP:
        return text

    # Extract ISO code from descriptions such as "USD - US Dollar".
    for token in re.findall(r"\b[A-Z]{3}\b", text):
        if token in CURRENCY_ID_MAP:
            return token

    # Match currency aliases
    for alias, code in sorted(
        _ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True
    ):
        if alias.isalnum():
            matched = re.search(
                rf"\b{re.escape(alias)}\b",
                text
            )
        else:
            matched = alias in text

        if matched and code in CURRENCY_ID_MAP:
            return code

    return ""


def detect_currency_from_text(document_text: str) -> str:
    """
    Detect currency from PDF text using currency markers.
    Returns the currency with the highest marker frequency.
    """

    text = document_text or ""

    best_code = ""
    best_count = 0

    for code, pattern in _SYMBOL_PATTERNS.items():
        count = len(
            re.findall(
                pattern,
                text,
                flags=re.IGNORECASE
            )
        )

        if count > best_count:
            best_code = code
            best_count = count

    return best_code


def resolve_currency_id(llm_currency="", document_text=""):
    """
    Resolve currency code and Zoho Creator currency record ID.

    Priority:
        1. LLM extracted currency
        2. PDF text currency detection
        3. Default INR

        Returns:
            (currency_code, currency_id)
            """

    code = normalize_currency_code(llm_currency)
    source = "LLM"

    # Fallback to PDF text detection
    if not code:
        code = detect_currency_from_text(document_text)
        source = "PDF text scan"

    # Fallback to default currency
    if not code or code not in CURRENCY_ID_MAP:
        code = DEFAULT_CURRENCY_CODE
        source = "default"

    currency_id = CURRENCY_ID_MAP.get(code)

    logger.info(
        "Currency resolved: %s (%s) -> %s",
        code,
        source,
        currency_id
    )

    return code, currency_id


