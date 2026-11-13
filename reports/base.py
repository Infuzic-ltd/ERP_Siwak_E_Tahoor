"""Building blocks shared by every report definition.

A report is a function ``build(company, start, end, fx_code) -> ReportResult``.
Every query must filter by ``company`` and aggregate in the database, so reports
stay fast with years of history.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from django.db.models import Sum

from core.rates import latest_rate

ZERO = Decimal("0")
FINANCIAL = "core.view_financial_reports"
OPERATIONAL = "core.view_reports"


@dataclass
class Col:
    label: str
    fmt: str = ""  # "" | pkr | money | qty | date | percent | fx
    currency: str = ""  # for fmt "fx": the display currency code


@dataclass
class ReportResult:
    columns: list
    rows: list
    totals: list | None = None
    note: str = ""


@dataclass
class Report:
    slug: str
    title: str
    group: str
    permission: str
    build: Callable
    uses_dates: bool = True
    description: str = ""
    extra: dict = field(default_factory=dict)


def margin(profit, revenue):
    return (profit / revenue * 100) if revenue else ZERO


def fx_rate(company, code):
    rate = latest_rate(company, code)
    return rate.rate if rate else None


def column_total(rows, index):
    return sum((row[index] or ZERO for row in rows), ZERO)


def ratio(part, whole):
    return (Decimal(part) / Decimal(whole) * 100) if whole else ZERO


def party_balances(company, ledger_field, as_of, sign):
    """Per party & currency balance from the ledger up to ``as_of`` (one grouped query).

    ``sign`` is +1 for customers (debit − credit) and −1 for suppliers (credit − debit).
    """
    from finance.models import LedgerEntry

    rows = (
        LedgerEntry.objects.filter(company=company, date__lte=as_of, **{f"{ledger_field}__isnull": False})
        .values(f"{ledger_field}__code", f"{ledger_field}__name", "currency")
        .annotate(debit=Sum("debit"), credit=Sum("credit"), debit_pkr=Sum("debit_pkr"), credit_pkr=Sum("credit_pkr"))
        .order_by(f"{ledger_field}__name", "currency")
    )
    for row in rows:
        balance = sign * (row["debit"] - row["credit"])
        if balance:
            yield {
                "code": row[f"{ledger_field}__code"],
                "name": row[f"{ledger_field}__name"],
                "currency": row["currency"],
                "balance": balance,
                "balance_pkr": sign * (row["debit_pkr"] - row["credit_pkr"]),
            }
