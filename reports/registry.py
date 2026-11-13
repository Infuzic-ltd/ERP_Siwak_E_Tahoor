"""Report definitions. Each report returns columns + rows; one template renders all and exports CSV.

Every query filters by company and date range and aggregates in the database,
so reports stay fast with years of history.
"""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from core.rates import latest_rate
from finance.models import Expense, ExpenseCategory, Payment, PaymentDirection, PaymentStatus
from inventory.services import dead_stock_items, expiring_batches, items_with_stock, low_stock_items
from purchasing.models import GoodsReceipt, PurchaseOrder, PurchaseOrderStatus
from sales.models import SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
AGING_BUCKETS = ((0, "Current"), (30, "1-30 days"), (60, "31-60 days"), (90, "61-90 days"), (None, "90+ days"))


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


def _margin(profit, revenue):
    return (profit / revenue * 100) if revenue else ZERO


def _fx_rate(company, code):
    rate = latest_rate(company, code)
    return rate.rate if rate else None


def sales_register(company, start, end, fx_code="USD"):
    invoices = (
        SalesInvoice.objects.filter(company=company, date__range=(start, end))
        .select_related("customer", "sales_order")
        .order_by("date", "id")
    )
    rows, totals = [], [ZERO, ZERO, ZERO]
    for inv in invoices:
        profit = inv.total_pkr - inv.cost_pkr
        rows.append([inv.date, inv.number, inv.customer.name, inv.sales_order.number, inv.currency, inv.total,
                     inv.exchange_rate, inv.total_pkr, inv.cost_pkr, profit])
        totals = [totals[0] + inv.total_pkr, totals[1] + inv.cost_pkr, totals[2] + profit]
    return ReportResult(
        columns=[Col("Date", "date"), Col("Invoice"), Col("Customer"), Col("Order"), Col("Cur."),
                 Col("Amount", "money"), Col("Rate"), Col("Amount (PKR)", "pkr"), Col("COGS (PKR)", "pkr"),
                 Col("Profit (PKR)", "pkr")],
        rows=rows,
        totals=["Total", "", "", "", "", "", ""] + totals,
    )


def profit_by_customer(company, start, end, fx_code="USD"):
    fx_rate = _fx_rate(company, fx_code)
    data = (
        SalesInvoice.objects.filter(company=company, date__range=(start, end))
        .values("customer__name", "customer__country")
        .annotate(invoices=Count("id"), revenue=Sum("total_pkr"), cost=Sum("cost_pkr"))
        .order_by("-revenue")
    )
    rows, totals = [], [ZERO, ZERO, ZERO]
    for row in data:
        profit = row["revenue"] - row["cost"]
        rows.append([row["customer__name"], row["customer__country"], row["invoices"], row["revenue"],
                     row["revenue"] / fx_rate if fx_rate else None, row["cost"], profit, _margin(profit, row["revenue"])])
        totals = [totals[0] + row["revenue"], totals[1] + row["cost"], totals[2] + profit]
    return ReportResult(
        columns=[Col("Customer"), Col("Country"), Col("Invoices", "qty"), Col("Revenue (PKR)", "pkr"),
                 Col(f"Revenue ({fx_code})", "fx", fx_code), Col("COGS (PKR)", "pkr"), Col("Gross Profit (PKR)", "pkr"),
                 Col("Margin", "percent")],
        rows=rows,
        totals=["Total", "", "", totals[0], totals[0] / fx_rate if fx_rate else None, totals[1], totals[2],
                _margin(totals[2], totals[0])],
        note=f"{fx_code} figures use the latest {fx_code} rate." if fx_rate else f"Add a {fx_code} rate to see {fx_code} figures.",
    )


def profit_by_product(company, start, end, fx_code="USD"):
    data = (
        SalesInvoiceLine.objects.filter(invoice__company=company, invoice__date__range=(start, end))
        .values("item__sku", "item__name")
        .annotate(qty=Sum("quantity"), revenue=Sum("line_total_pkr"), cost=Sum("cost_pkr"))
        .order_by("-revenue")
    )
    rows, totals = [], [ZERO, ZERO, ZERO]
    for row in data:
        profit = row["revenue"] - row["cost"]
        rows.append([row["item__sku"], row["item__name"], row["qty"], row["revenue"], row["cost"], profit,
                     _margin(profit, row["revenue"])])
        totals = [totals[0] + row["revenue"], totals[1] + row["cost"], totals[2] + profit]
    return ReportResult(
        columns=[Col("SKU"), Col("Product"), Col("Qty Sold", "qty"), Col("Revenue (PKR)", "pkr"),
                 Col("COGS (PKR)", "pkr"), Col("Gross Profit (PKR)", "pkr"), Col("Margin", "percent")],
        rows=rows,
        totals=["Total", "", "", *totals, _margin(totals[2], totals[0])],
    )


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
        note=f"Gross margin {_margin(revenue - cogs, revenue):.1f}% · Net margin {_margin(net, revenue):.1f}%",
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
    receipts = (
        Payment.objects.filter(company=company, date__range=(start, end), direction=PaymentDirection.IN)
        .annotate(month=TruncMonth("date")).values("month").annotate(total=Sum("amount_pkr"))
    )
    payments = (
        Payment.objects.filter(company=company, date__range=(start, end), direction=PaymentDirection.OUT)
        .annotate(month=TruncMonth("date")).values("month").annotate(total=Sum("amount_pkr"))
    )
    expenses = (
        Expense.objects.filter(company=company, date__range=(start, end))
        .annotate(month=TruncMonth("date")).values("month").annotate(total=Sum("amount_pkr"))
    )
    months = {}
    for key, source in (("in", receipts), ("out", payments), ("exp", expenses)):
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


def purchase_register(company, start, end, fx_code="USD"):
    receipts = (
        GoodsReceipt.objects.filter(company=company, date__range=(start, end))
        .select_related("supplier", "purchase_order")
        .order_by("date", "id")
    )
    rows = [[r.date, r.number, r.supplier.name, r.purchase_order.number, r.supplier_invoice_no, r.currency,
             r.total, r.total_pkr, r.get_payment_status_display()] for r in receipts]
    return ReportResult(
        columns=[Col("Date", "date"), Col("GRN"), Col("Supplier"), Col("PO"), Col("Supplier Inv."), Col("Cur."),
                 Col("Amount", "money"), Col("Amount (PKR)", "pkr"), Col("Payment")],
        rows=rows,
        totals=["Total", "", "", "", "", "", "", sum((r[7] for r in rows), ZERO), ""] if rows else None,
    )


def stock_valuation(company, start, end, fx_code="USD"):
    fx_rate = _fx_rate(company, fx_code)
    items = items_with_stock(company).filter(is_active=True).order_by("category", "name")
    rows, total = [], ZERO
    for item in items:
        value = item.on_hand * item.avg_cost
        total += value
        rows.append([item.sku, item.name, item.get_category_display(), item.on_hand, item.get_unit_display(),
                     item.avg_cost, value, value / fx_rate if fx_rate else None])
    return ReportResult(
        columns=[Col("SKU"), Col("Item"), Col("Category"), Col("On Hand", "qty"), Col("Unit"),
                 Col("Avg Cost (PKR)", "pkr"), Col("Value (PKR)", "pkr"), Col(f"Value ({fx_code})", "fx", fx_code)],
        rows=rows,
        totals=["Total", "", "", "", "", "", total, total / fx_rate if fx_rate else None],
    )


def low_stock(company, start, end, fx_code="USD"):
    rows = [[i.sku, i.name, i.get_category_display(), i.on_hand, i.reorder_level, i.reorder_qty,
             i.preferred_supplier.name if i.preferred_supplier else "—"] for i in low_stock_items(company)]
    return ReportResult(
        columns=[Col("SKU"), Col("Item"), Col("Category"), Col("On Hand", "qty"), Col("Reorder Level", "qty"),
                 Col("Reorder Qty", "qty"), Col("Preferred Supplier")],
        rows=rows,
    )


def dead_stock(company, start, end, fx_code="USD"):
    rows = [[i.sku, i.name, i.on_hand, i.last_movement, i.on_hand * i.avg_cost] for i in dead_stock_items(company)]
    return ReportResult(
        columns=[Col("SKU"), Col("Item"), Col("On Hand", "qty"), Col("Last Movement", "date"),
                 Col("Value (PKR)", "pkr")],
        rows=rows,
        note=f"Items with stock but no movement in the last {company.dead_stock_days} days.",
    )


def expiry_report(company, start, end, fx_code="USD"):
    today = timezone.localdate()
    rows = []
    for batch in expiring_batches(company):
        days = (batch.expiry_date - today).days
        rows.append([batch.batch_no, batch.item.name, batch.mfg_date, batch.expiry_date,
                     "Expired" if days <= 0 else f"{days} days", batch.on_hand,
                     "Blocked" if batch.is_blocked or days <= 0 else "Usable"])
    return ReportResult(
        columns=[Col("Batch"), Col("Item"), Col("Mfg", "date"), Col("Expiry", "date"), Col("Expires In"),
                 Col("On Hand", "qty"), Col("Status")],
        rows=rows,
        note=f"Expired batches, and batches expiring within {company.expiry_alert_days} days.",
    )


def overdue_purchase_orders(company, start, end, fx_code="USD"):
    today = timezone.localdate()
    orders = (
        PurchaseOrder.objects.filter(
            company=company, status__in=[PurchaseOrderStatus.ORDERED, PurchaseOrderStatus.PARTIAL],
            expected_date__lt=today,
        )
        .select_related("supplier")
        .order_by("expected_date")
    )
    rows = [[po.number, po.supplier.name, po.order_date, po.expected_date, (today - po.expected_date).days,
             po.get_status_display()] for po in orders]
    return ReportResult(
        columns=[Col("PO"), Col("Supplier"), Col("Ordered", "date"), Col("Expected", "date"),
                 Col("Days Late", "qty"), Col("Status")],
        rows=rows,
    )


FINANCIAL = "core.view_financial_reports"
OPERATIONAL = "core.view_reports"

REPORTS = [
    Report("profit-loss", "Profit & Loss", "Finance", FINANCIAL, profit_and_loss,
           description="Revenue, COGS, expenses and FX gain/loss in PKR."),
    Report("profit-by-product", "Profit by Product", "Finance", FINANCIAL, profit_by_product),
    Report("profit-by-customer", "Profit by Customer", "Finance", FINANCIAL, profit_by_customer,
           description="Revenue in PKR and USD with margins."),
    Report("sales-register", "Sales Register", "Sales", FINANCIAL, sales_register),
    Report("receivables-aging", "Receivables Aging", "Finance", FINANCIAL, receivables_aging,
           description="Uses the 'To' date as the as-of date."),
    Report("payables-aging", "Payables Aging", "Finance", FINANCIAL, payables_aging,
           description="Uses the 'To' date as the as-of date."),
    Report("cash-flow", "Cash Flow (Inflow / Outflow)", "Finance", FINANCIAL, cash_flow),
    Report("purchase-register", "Purchase Register", "Purchasing", OPERATIONAL, purchase_register),
    Report("overdue-pos", "Late Purchase Orders (Lead-time Alerts)", "Purchasing", OPERATIONAL,
           overdue_purchase_orders, uses_dates=False),
    Report("stock-valuation", "Stock Valuation", "Inventory", FINANCIAL, stock_valuation, uses_dates=False),
    Report("low-stock", "Low Stock Alert", "Inventory", OPERATIONAL, low_stock, uses_dates=False),
    Report("dead-stock", "Dead Stock", "Inventory", OPERATIONAL, dead_stock, uses_dates=False),
    Report("expiry", "Batch Expiry", "Inventory", OPERATIONAL, expiry_report, uses_dates=False),
]
REPORTS_BY_SLUG = {report.slug: report for report in REPORTS}
