import datetime

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth

from finance.models import PaymentStatus
from sales.models import DeliveryLine, SalesInvoice, SalesInvoiceLine, SalesOrder

from ..base import ZERO, Col, ReportResult, column_total, fx_rate, margin, party_balances, ratio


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


def sales_invoice_report(company, start, end, fx_code="USD"):
    """Every invoice with what was paid and what is still due."""
    invoices = (
        SalesInvoice.objects.filter(company=company, date__range=(start, end))
        .select_related("customer", "sales_order")
        .order_by("date", "id")
    )
    rows = []
    for inv in invoices:
        outstanding = inv.total - inv.amount_paid
        rows.append([inv.date, inv.number, inv.customer.name, inv.sales_order.number, inv.due_date, inv.currency,
                     inv.total, inv.amount_paid, outstanding, inv.total_pkr, outstanding * inv.exchange_rate,
                     "Overdue" if inv.is_overdue else inv.get_payment_status_display()])
    return ReportResult(
        columns=[Col("Date", "date"), Col("Invoice"), Col("Customer"), Col("Order"), Col("Due", "date"),
                 Col("Cur."), Col("Amount", "money"), Col("Paid", "money"), Col("Outstanding", "money"),
                 Col("Amount (PKR)", "pkr"), Col("Outstanding (PKR)", "pkr"), Col("Status")],
        rows=rows,
        totals=["Total", "", "", "", "", "", "", "", "", column_total(rows, 9), column_total(rows, 10), ""]
        if rows else None,
        note="Outstanding in PKR uses each invoice's locked rate.",
    )


def sales_order_report(company, start, end, fx_code="USD"):
    orders = (
        SalesOrder.objects.filter(company=company, order_date__range=(start, end))
        .select_related("customer")
        .annotate(ordered=Sum("lines__quantity"), dispatched=Sum("lines__delivered_qty"))
        .order_by("order_date", "id")
    )
    rows = []
    for order in orders:
        rows.append([order.order_date, order.number, order.customer.name, order.destination_country or "—",
                     order.currency, order.total, order.total_pkr, order.ordered or ZERO, order.dispatched or ZERO,
                     ratio(order.dispatched or 0, order.ordered or 0), order.get_status_display()])
    return ReportResult(
        columns=[Col("Date", "date"), Col("Order"), Col("Customer"), Col("Destination"), Col("Cur."),
                 Col("Total", "money"), Col("Total (PKR)", "pkr"), Col("Ordered Qty", "qty"),
                 Col("Dispatched Qty", "qty"), Col("Dispatched", "percent"), Col("Status")],
        rows=rows,
        totals=["Total", "", "", "", "", "", column_total(rows, 6), column_total(rows, 7), column_total(rows, 8),
                "", ""] if rows else None,
        note="Draft orders show no PKR total until their rate is locked on confirmation.",
    )


def customer_balances(company, start, end, fx_code="USD"):
    """What each customer owes as of the 'To' date, with overdue invoices."""
    overdue = dict(
        SalesInvoice.objects.filter(company=company, due_date__lt=end, date__lte=end)
        .exclude(payment_status=PaymentStatus.PAID)
        .values_list("customer__code")
        .annotate(count=Count("id"))
    )
    rows = [[b["code"], b["name"], b["currency"], b["balance"], b["balance_pkr"], overdue.get(b["code"], 0)]
            for b in party_balances(company, "customer", end, sign=1)]
    return ReportResult(
        columns=[Col("Code"), Col("Customer"), Col("Cur."), Col("Balance", "money"), Col("Balance (PKR)", "pkr"),
                 Col("Overdue Invoices", "qty")],
        rows=rows,
        totals=["Total", "", "", "", column_total(rows, 4), sum(r[5] for r in rows)] if rows else None,
        note="As of the 'To' date. Positive = the customer owes you. PKR at the rates the entries were booked.",
    )


def dispatch_report(company, start, end, fx_code="USD"):
    """What left the warehouse, with batch numbers: export & customs traceability."""
    lines = (
        DeliveryLine.objects.filter(delivery__company=company, delivery__date__range=(start, end))
        .select_related("delivery__sales_order__customer", "item", "batch")
        .order_by("delivery__date", "delivery_id", "id")
    )
    rows = [[line.delivery.date, line.delivery.number, line.delivery.sales_order.number,
             line.delivery.sales_order.customer.name, line.item.name,
             line.batch.batch_no if line.batch else "—", line.batch.expiry_date if line.batch else None,
             line.quantity] for line in lines]
    return ReportResult(
        columns=[Col("Date", "date"), Col("Delivery Note"), Col("Order"), Col("Customer"), Col("Item"),
                 Col("Batch"), Col("Expiry", "date"), Col("Qty", "qty")],
        rows=rows,
        totals=["Total", "", "", "", "", "", None, column_total(rows, 7)] if rows else None,
    )


def monthly_sales(company, start, end, fx_code="USD"):
    rate = fx_rate(company, fx_code)
    data = (
        SalesInvoice.objects.filter(company=company, date__range=(start, end))
        .annotate(month=TruncMonth("date"))
        .values("month")
        .annotate(invoices=Count("id"), revenue=Sum("total_pkr"), cost=Sum("cost_pkr"))
        .order_by("month")
    )
    rows = []
    for row in data:
        month = row["month"].date() if isinstance(row["month"], datetime.datetime) else row["month"]
        profit = row["revenue"] - row["cost"]
        rows.append([month.strftime("%b %Y"), row["invoices"], row["revenue"],
                     row["revenue"] / rate if rate else None, row["cost"], profit, margin(profit, row["revenue"])])
    revenue, cost = column_total(rows, 2), column_total(rows, 4)
    return ReportResult(
        columns=[Col("Month"), Col("Invoices", "qty"), Col("Revenue (PKR)", "pkr"),
                 Col(f"Revenue ({fx_code})", "fx", fx_code), Col("COGS (PKR)", "pkr"),
                 Col("Gross Profit (PKR)", "pkr"), Col("Margin", "percent")],
        rows=rows,
        totals=["Total", sum(r[1] for r in rows), revenue, revenue / rate if rate else None, cost,
                revenue - cost, margin(revenue - cost, revenue)] if rows else None,
    )


def profit_by_customer(company, start, end, fx_code="USD"):
    rate = fx_rate(company, fx_code)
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
                     row["revenue"] / rate if rate else None, row["cost"], profit, margin(profit, row["revenue"])])
        totals = [totals[0] + row["revenue"], totals[1] + row["cost"], totals[2] + profit]
    return ReportResult(
        columns=[Col("Customer"), Col("Country"), Col("Invoices", "qty"), Col("Revenue (PKR)", "pkr"),
                 Col(f"Revenue ({fx_code})", "fx", fx_code), Col("COGS (PKR)", "pkr"),
                 Col("Gross Profit (PKR)", "pkr"), Col("Margin", "percent")],
        rows=rows,
        totals=["Total", "", "", totals[0], totals[0] / rate if rate else None, totals[1], totals[2],
                margin(totals[2], totals[0])],
        note=f"{fx_code} figures use the latest {fx_code} rate." if rate else f"Add a {fx_code} rate to see {fx_code} figures.",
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
                     margin(profit, row["revenue"])])
        totals = [totals[0] + row["revenue"], totals[1] + row["cost"], totals[2] + profit]
    return ReportResult(
        columns=[Col("SKU"), Col("Product"), Col("Qty Sold", "qty"), Col("Revenue (PKR)", "pkr"),
                 Col("COGS (PKR)", "pkr"), Col("Gross Profit (PKR)", "pkr"), Col("Margin", "percent")],
        rows=rows,
        totals=["Total", "", "", *totals, margin(totals[2], totals[0])],
    )

