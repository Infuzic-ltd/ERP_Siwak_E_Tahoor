import datetime

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth

from finance.models import Expense, ExpenseCategory, Payment, PaymentDirection, PaymentStatus
from finance.services import account_balances
from purchasing.models import GoodsReceipt
from sales.models import SalesInvoice

from ..base import ZERO, Col, ReportResult, column_total, margin, ratio

AGING_BUCKETS = ((0, "Current"), (30, "1-30 days"), (60, "31-60 days"), (90, "61-90 days"), (None, "90+ days"))


def profit_and_loss(company, start, end, fx_code="USD"):
    sales = SalesInvoice.objects.filter(company=company, date__range=(start, end)).aggregate(
        revenue=Sum("total_pkr"), cost=Sum("cost_pkr")
    )
    revenue, cogs = sales["revenue"] or ZERO, sales["cost"] or ZERO
    expenses = dict(
        Expense.objects.filter(company=company, date__range=(start, end))
        .values_list("category")
        .annotate(total=Sum("amount_pkr"))
    )
    fx = Payment.objects.filter(company=company, date__range=(start, end)).aggregate(total=Sum("fx_gain_loss_pkr"))[
        "total"
    ] or ZERO
    rows = [["Sales revenue", revenue], ["Cost of goods sold", -cogs], ["Gross profit", revenue - cogs]]
    total_expenses = ZERO
    for code, label in ExpenseCategory.choices:
        if code in expenses:
            rows.append([f"   {label}", -expenses[code]])
            total_expenses += expenses[code]
    rows.append(["Total operating expenses", -total_expenses])
    rows.append(["Realised FX gain / (loss)", fx])
    net = revenue - cogs - total_expenses + fx
    return ReportResult(
        columns=[Col("Line"), Col("Amount (PKR)", "pkr")],
        rows=rows,
        totals=["Net profit", net],
        note=f"Gross margin {margin(revenue - cogs, revenue):.1f}% · Net margin {margin(net, revenue):.1f}%",
    )


def _aging(company, model, party_field, as_of):
    documents = (
        model.objects.filter(company=company, date__lte=as_of)
        .exclude(payment_status=PaymentStatus.PAID)
        .select_related(party_field)
    )
    parties = {}
    for doc in documents:
        party = getattr(doc, party_field)
        outstanding_pkr = (doc.total - doc.amount_paid) * doc.exchange_rate
        due = getattr(doc, "due_date", None) or doc.date
        days = (as_of - due).days
        buckets = parties.setdefault(party.name, [ZERO] * len(AGING_BUCKETS))
        for index, (limit, _) in enumerate(AGING_BUCKETS):
            if limit is None or days <= limit:
                buckets[index] += outstanding_pkr
                break
    rows = [[name, *buckets, sum(buckets)] for name, buckets in sorted(parties.items())]
    totals = ["Total"] + [sum(row[i] for row in rows) for i in range(1, len(AGING_BUCKETS) + 2)] if rows else None
    columns = [Col(party_field.title())] + [Col(label, "pkr") for _, label in AGING_BUCKETS] + [Col("Total", "pkr")]
    return ReportResult(columns=columns, rows=rows, totals=totals,
                        note="Outstanding converted to PKR at each document's locked rate; days past due date.")


def receivables_aging(company, start, end, fx_code="USD"):
    return _aging(company, SalesInvoice, "customer", end)


def payables_aging(company, start, end, fx_code="USD"):
    return _aging(company, GoodsReceipt, "supplier", end)


def cash_flow(company, start, end, fx_code="USD"):
    def monthly(queryset):
        return queryset.annotate(month=TruncMonth("date")).values("month").annotate(total=Sum("amount_pkr"))

    payments = Payment.objects.filter(company=company, date__range=(start, end))
    sources = (
        ("in", monthly(payments.filter(direction=PaymentDirection.IN))),
        ("out", monthly(payments.filter(direction=PaymentDirection.OUT))),
        ("exp", monthly(Expense.objects.filter(company=company, date__range=(start, end)))),
    )
    months = {}
    for key, source in sources:
        for row in source:
            month = row["month"]
            month = month.date() if isinstance(month, datetime.datetime) else month
            months.setdefault(month, {"in": ZERO, "out": ZERO, "exp": ZERO})[key] += row["total"]
    rows, running = [], ZERO
    for month in sorted(months):
        values = months[month]
        net = values["in"] - values["out"] - values["exp"]
        running += net
        rows.append([month.strftime("%b %Y"), values["in"], values["out"], values["exp"], net, running])
    totals = ["Total"] + [sum(r[i] for r in rows) for i in (1, 2, 3, 4)] + [running] if rows else None
    return ReportResult(
        columns=[Col("Month"), Col("Inflow: customer receipts", "pkr"), Col("Outflow: supplier payments", "pkr"),
                 Col("Outflow: expenses", "pkr"), Col("Net cash flow", "pkr"), Col("Cumulative", "pkr")],
        rows=rows,
        totals=totals,
    )


def receipts_and_payments(company, start, end, fx_code="USD"):
    payments = (
        Payment.objects.filter(company=company, date__range=(start, end))
        .select_related("customer", "supplier", "account", "sales_invoice", "goods_receipt")
        .order_by("date", "id")
    )
    rows = []
    for p in payments:
        against = p.sales_invoice or p.goods_receipt
        signed_pkr = p.amount_pkr if p.direction == PaymentDirection.IN else -p.amount_pkr
        rows.append([p.date, p.number, "Receipt" if p.direction == PaymentDirection.IN else "Payment",
                     p.party.name, p.account.name, p.get_method_display(), p.reference or "—",
                     against.number if against else "—", p.currency, p.amount, signed_pkr, p.fx_gain_loss_pkr])
    return ReportResult(
        columns=[Col("Date", "date"), Col("Number"), Col("Type"), Col("Party"), Col("Account"), Col("Method"),
                 Col("Reference"), Col("Against"), Col("Cur."), Col("Amount", "money"), Col("Net (PKR)", "pkr"),
                 Col("FX Gain/(Loss)", "pkr")],
        rows=rows,
        totals=["Total", "", "", "", "", "", "", "", "", "", column_total(rows, 10), column_total(rows, 11)]
        if rows else None,
        note="Net (PKR): receipts positive, payments negative.",
    )


def expenses_by_category(company, start, end, fx_code="USD"):
    data = (
        Expense.objects.filter(company=company, date__range=(start, end))
        .values("category")
        .annotate(count=Count("id"), total=Sum("amount_pkr"))
        .order_by("-total")
    )
    labels = dict(ExpenseCategory.choices)
    grand_total = sum((row["total"] for row in data), ZERO)
    rows = [[labels.get(row["category"], row["category"]), row["count"], row["total"], ratio(row["total"], grand_total)]
            for row in data]
    return ReportResult(
        columns=[Col("Category"), Col("Entries", "qty"), Col("Amount (PKR)", "pkr"), Col("Share", "percent")],
        rows=rows,
        totals=["Total", sum(r[1] for r in rows), grand_total, ""] if rows else None,
    )


def cash_bank_balances(company, start, end, fx_code="USD"):
    rows = [[a.name, a.get_account_type_display(), a.currency, a.opening_balance, a.inflow, a.outflow, a.balance]
            for a in account_balances(company)]
    return ReportResult(
        columns=[Col("Account"), Col("Type"), Col("Cur."), Col("Opening", "money"), Col("Inflow", "money"),
                 Col("Outflow", "money"), Col("Balance", "money")],
        rows=rows,
        note="Current balances, each in its account's own currency.",
    )
