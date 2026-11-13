import urllib.parse
from decimal import Decimal, InvalidOperation

from django import template
from django.templatetags.static import static
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html

from core.currency import CURRENCY_SYMBOLS

register = template.Library()

STATUS_COLORS = {
    "DRAFT": "secondary",
    "QUEUED": "secondary",
    "CONFIRMED": "primary",
    "ORDERED": "primary",
    "BOOKED": "primary",
    "ON_HOLD": "warning",
    "PENDING": "warning",
    "SKIPPED": "warning",
    "FILED": "warning",
    "PARTIAL": "info",
    "SHIPPED": "info",
    "IN_TRANSIT": "info",
    "AT_PORT": "info",
    "CUSTOMS": "info",
    "OUT_FOR_DELIVERY": "info",
    "READY": "info",
    "DELIVERED": "success",
    "RECEIVED": "success",
    "COMPLETED": "success",
    "PAID": "success",
    "SENT": "success",
    "CLEARED": "success",
    "ACTIVE": "success",
    "OK": "success",
    "UNPAID": "danger",
    "OVERDUE": "danger",
    "FAILED": "danger",
    "HELD": "danger",
    "BLOCKED": "danger",
    "EXPIRED": "danger",
    "SHORTAGE": "danger",
    "CANCELLED": "dark",
}


def _to_decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


@register.filter
def money(value, currency="PKR"):
    number = _to_decimal(value)
    if number is None:
        return "—"
    symbol = CURRENCY_SYMBOLS.get(currency or "PKR", currency)
    sign = "-" if number < 0 else ""
    return f"{sign}{symbol} {abs(number):,.2f}"


@register.filter
def pkr(value):
    return money(value, "PKR")


@register.filter
def qty(value):
    number = _to_decimal(value)
    if number is None:
        return "—"
    text = f"{number:,.3f}".rstrip("0").rstrip(".")
    return text or "0"


@register.filter
def percent(value):
    number = _to_decimal(value)
    return "—" if number is None else f"{number:,.1f}%"


@register.simple_tag
def status_badge(code, label=None):
    color = STATUS_COLORS.get(str(code), "secondary")
    return format_html('<span class="badge rounded-pill text-bg-{}">{}</span>', color, label or code)


CURRENCY_FLAGS = {"PKR": "img/flag-pk.svg", "USD": "img/flag-us.svg"}


@register.simple_tag
def currency_badge(code, size=22):
    """Round flag for PKR/USD, a code badge for other currencies."""
    if code in CURRENCY_FLAGS:
        return format_html(
            '<img src="{}" alt="{}" width="{}" height="{}" class="cur-flag">',
            static(CURRENCY_FLAGS[code]), code, size, size,
        )
    return format_html('<span class="cur-flag cur-code" style="width:{}px;height:{}px">{}</span>', size, size, code[:2])


@register.filter
def convert(value, rate):
    """PKR amount → foreign currency at ``rate`` (PKR per unit)."""
    number, divisor = _to_decimal(value), _to_decimal(rate)
    if number is None or not divisor:
        return None
    return number / divisor


@register.filter
def multiply(value, factor):
    number, other = _to_decimal(value), _to_decimal(factor)
    if number is None or other is None:
        return None
    return number * other


@register.simple_tag(takes_context=True)
def active(context, *prefixes):
    """'active' when the current URL name starts with any prefix (sidebar highlighting)."""
    match = getattr(context.get("request"), "resolver_match", None)
    name = getattr(match, "url_name", "") or ""
    return "active" if any(name.startswith(prefix) for prefix in prefixes) else ""


@register.filter
def user_role(user):
    from core.roles import ROLE_NAMES

    names = [group.name for group in user.groups.all() if group.name in ROLE_NAMES]
    if user.is_superuser:
        return "Super Admin"
    return ", ".join(names) or "No role"


@register.filter
def initials(user):
    full_name = getattr(user, "get_full_name", lambda: "")()
    name = full_name or getattr(user, "username", "") or "?"
    parts = [part for part in name.split() if part]
    return ("".join(part[0] for part in parts[:2]) or name[:2]).upper()


@register.filter
def wa_link(phone, text=""):
    """Click-to-chat link; works without any WhatsApp API credentials."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={urllib.parse.quote(text or '')}"


def resolve(obj, path):
    value = obj
    for part in path.split("."):
        if value is None:
            return None
        value = getattr(value, part, None)
        if callable(value):
            value = value()
    return value


@register.simple_tag
def cell(obj, column):
    """Render one cell of the generic list table based on the Column spec."""
    value = resolve(obj, column.accessor)
    if column.fmt == "money":
        text = money(value, getattr(obj, "currency", "PKR"))
    elif column.fmt == "pkr":
        text = money(value, "PKR")
    elif column.fmt == "qty":
        text = qty(value)
    elif column.fmt == "date":
        text = date_format(value, "d M Y") if value else "—"
    elif column.fmt == "datetime":
        text = date_format(timezone.localtime(value), "d M Y H:i") if value else "—"
    elif column.fmt == "bool":
        return format_html('<i class="bi {}"></i>', "bi-check-circle-fill text-success" if value else "bi-dash text-muted")
    elif column.fmt == "badge":
        base = column.accessor.replace("get_", "").replace("_display", "")
        return status_badge(resolve(obj, base), value)
    else:
        text = "—" if value in (None, "") else value
    if column.link and hasattr(obj, "get_absolute_url"):
        return format_html('<a href="{}" class="fw-semibold">{}</a>', obj.get_absolute_url(), text)
    return text
