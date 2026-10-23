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
]
CURRENCY_CODES = [code for code, _ in CURRENCY_CHOICES]
FOREIGN_CURRENCIES = [code for code in CURRENCY_CODES if code != BASE_CURRENCY]

CURRENCY_SYMBOLS = {
    "PKR": "₨",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "AED": "AED",
    "SAR": "SAR",
}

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
