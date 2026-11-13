"""Plain-text cell formatting for exported reports (PDF). Mirrors templates/reports/_value.html.

Money is written without currency symbols because the column header already
names the currency (and the ₨ glyph is missing from the standard PDF fonts).
"""
import datetime
from decimal import Decimal

EMPTY = "—"


def format_cell(value, col):
    if value is None:
        return EMPTY
    if value == "":
        return ""
    if col.fmt in ("pkr", "money", "fx") and isinstance(value, (int, float, Decimal)):
        return f"{Decimal(value):,.2f}"
    if col.fmt == "qty" and isinstance(value, (int, float, Decimal)):
        return f"{Decimal(value):,.3f}".rstrip("0").rstrip(".") or "0"
    if col.fmt == "percent" and isinstance(value, (int, float, Decimal)):
        return f"{Decimal(value):,.1f}%"
    if isinstance(value, datetime.date):
        return value.strftime("%d %b %Y")
    return str(value)
