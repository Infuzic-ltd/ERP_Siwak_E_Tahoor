"""Currency constants and helpers. PKR is the base (books) currency."""
from decimal import ROUND_HALF_UP, Decimal

BASE_CURRENCY = "PKR"

CURRENCY_CHOICES = [
    ("PKR", "PKR - Pakistani Rupee"),
    ("USD", "USD - US Dollar"),
    ("EUR", "EUR - Euro"),
    ("GBP", "GBP - British Pound"),
    ("AED", "AED - UAE Dirham"),
    ("SAR", "SAR - Saudi Riyal"),
    ("QAR", "QAR - Qatari Riyal"),
    ("KWD", "KWD - Kuwaiti Dinar"),
    ("OMR", "OMR - Omani Rial"),
    ("BHD", "BHD - Bahraini Dinar"),
    ("CNY", "CNY - Chinese Yuan"),
    ("CAD", "CAD - Canadian Dollar"),
    ("AUD", "AUD - Australian Dollar"),
    ("MYR", "MYR - Malaysian Ringgit"),
    ("TRY", "TRY - Turkish Lira"),
]
CURRENCY_CODES = [code for code, _ in CURRENCY_CHOICES]
FOREIGN_CURRENCIES = [code for code in CURRENCY_CODES if code != BASE_CURRENCY]
FOREIGN_CURRENCY_CHOICES = [choice for choice in CURRENCY_CHOICES if choice[0] != BASE_CURRENCY]

CURRENCY_SYMBOLS = {
    "PKR": "₨",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CNY": "¥",
    "TRY": "₺",
}

# The second currency the user views figures in (dashboard, top bar, PKR/… toggles).
DEFAULT_DISPLAY_CURRENCY = "USD"
DISPLAY_CURRENCY_SESSION_KEY = "display_currency"


def display_currency(request):
    code = request.session.get(DISPLAY_CURRENCY_SESSION_KEY, DEFAULT_DISPLAY_CURRENCY)
    return code if code in FOREIGN_CURRENCIES else DEFAULT_DISPLAY_CURRENCY

MONEY_PLACES = Decimal("0.01")
RATE_PLACES = Decimal("0.0001")
QTY_PLACES = Decimal("0.001")


def round_money(value):
    return Decimal(value or 0).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def round_qty(value):
    return Decimal(value or 0).quantize(QTY_PLACES, rounding=ROUND_HALF_UP)


def to_base(amount, exchange_rate):
    """Convert an amount in document currency to PKR using the locked rate."""
    return round_money(Decimal(amount or 0) * Decimal(exchange_rate or 1))


def from_base(amount_pkr, exchange_rate):
    if not exchange_rate:
        return Decimal("0")
    return round_money(Decimal(amount_pkr or 0) / Decimal(exchange_rate))
