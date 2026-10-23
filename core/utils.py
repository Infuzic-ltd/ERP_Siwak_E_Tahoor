import calendar
import datetime


def add_months(date, months):
    """Calendar-aware month addition (31 Aug + 6 months -> 28/29 Feb)."""
    month_index = date.month - 1 + months
    year = date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(date.day, calendar.monthrange(year, month)[1])
    return datetime.date(year, month, day)


def parse_date(value, default=None):
    if not value:
        return default
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return default


def month_start(date):
    return date.replace(day=1)
