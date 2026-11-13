from django.db.models import Count, F, Sum
from django.utils import timezone

from purchasing.models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine, PurchaseOrderStatus

from ..base import ZERO, Col, ReportResult, column_total, party_balances, ratio

OPEN_PO_STATUSES = [PurchaseOrderStatus.ORDERED, PurchaseOrderStatus.PARTIAL]


def purchase_order_report(company, start, end, fx_code="USD"):
    today = timezone.localdate()
    orders = (
        PurchaseOrder.objects.filter(company=company, order_date__range=(start, end))
        .select_related("supplier")
        .annotate(ordered=Sum("lines__quantity"), received=Sum("lines__received_qty"))
        .order_by("order_date", "id")
    )
    rows = []
    for po in orders:
        total_pkr = po.total * po.exchange_rate if po.exchange_rate else None
        late = po.status in OPEN_PO_STATUSES and po.expected_date and po.expected_date < today
        rows.append([po.order_date, po.number, po.supplier.name, po.expected_date, po.currency, po.total, total_pkr,
                     po.ordered or ZERO, po.received or ZERO, ratio(po.received or 0, po.ordered or 0),
                     f"{po.get_status_display()} (late)" if late else po.get_status_display()])
    return ReportResult(
        columns=[Col("Date", "date"), Col("PO"), Col("Supplier"), Col("Expected", "date"), Col("Cur."),
                 Col("Total", "money"), Col("Total (PKR)", "pkr"), Col("Ordered Qty", "qty"),
                 Col("Received Qty", "qty"), Col("Received", "percent"), Col("Status")],
        rows=rows,
        totals=["Total", "", "", None, "", "", column_total(rows, 6), column_total(rows, 7), column_total(rows, 8),
                "", ""] if rows else None,
        note="Draft POs show no PKR total until the rate is locked when sent.",
    )


def pending_deliveries(company, start, end, fx_code="USD"):
    """Every PO line still waiting for goods, oldest expected first."""
    today = timezone.localdate()
    lines = (
        PurchaseOrderLine.objects.filter(order__company=company, order__status__in=OPEN_PO_STATUSES,
                                         received_qty__lt=F("quantity"))
        .select_related("order__supplier", "item")
        .order_by("order__expected_date", "order_id")
    )
    rows = []
    for line in lines:
        expected = line.order.expected_date
        rows.append([line.order.number, line.order.supplier.name, line.item.name, line.quantity, line.received_qty,
                     line.remaining_qty, expected, max((today - expected).days, 0) if expected else 0])
    return ReportResult(
        columns=[Col("PO"), Col("Supplier"), Col("Item"), Col("Ordered", "qty"), Col("Received", "qty"),
                 Col("Pending", "qty"), Col("Expected", "date"), Col("Days Late", "qty")],
        rows=rows,
    )


def supplier_balances(company, start, end, fx_code="USD"):
    rows = [[b["code"], b["name"], b["currency"], b["balance"], b["balance_pkr"]]
            for b in party_balances(company, "supplier", end, sign=-1)]
    return ReportResult(
        columns=[Col("Code"), Col("Supplier"), Col("Cur."), Col("Balance", "money"), Col("Balance (PKR)", "pkr")],
        rows=rows,
        totals=["Total", "", "", "", column_total(rows, 4)] if rows else None,
        note="As of the 'To' date. Positive = you owe the supplier.",
    )


def purchases_by_supplier(company, start, end, fx_code="USD"):
    data = (
        GoodsReceipt.objects.filter(company=company, date__range=(start, end))
        .values("supplier__name")
        .annotate(receipts=Count("id"), total=Sum("total_pkr"))
        .order_by("-total")
    )
    grand_total = sum((row["total"] for row in data), ZERO)
    rows = [[row["supplier__name"], row["receipts"], row["total"], ratio(row["total"], grand_total)] for row in data]
    return ReportResult(
        columns=[Col("Supplier"), Col("Goods Receipts", "qty"), Col("Purchased (PKR)", "pkr"), Col("Share", "percent")],
        rows=rows,
        totals=["Total", sum(r[1] for r in rows), grand_total, ""] if rows else None,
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
        totals=["Total", "", "", "", "", "", "", column_total(rows, 7), ""] if rows else None,
    )


def overdue_purchase_orders(company, start, end, fx_code="USD"):
    today = timezone.localdate()
    orders = (
        PurchaseOrder.objects.filter(company=company, status__in=OPEN_PO_STATUSES, expected_date__lt=today)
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
