from django.db.models import Q, Sum
from django.utils import timezone

from inventory.models import StockMovement, Unit
from inventory.services import dead_stock_items, expiring_batches, items_with_stock, low_stock_items
from production.models import ProductionOrder, ProductionStatus

from ..base import ZERO, Col, ReportResult, column_total, fx_rate


def stock_movement_summary(company, start, end, fx_code="USD"):
    """Opening, in, out and closing quantity per item for the period (one grouped query)."""
    data = (
        StockMovement.objects.filter(company=company, date__lte=end)
        .values("item__sku", "item__name", "item__unit")
        .annotate(
            opening=Sum("quantity", filter=Q(date__lt=start)),
            qty_in=Sum("quantity", filter=Q(date__gte=start, quantity__gt=0)),
            qty_out=Sum("quantity", filter=Q(date__gte=start, quantity__lt=0)),
        )
        .order_by("item__name")
    )
    rows = []
    for row in data:
        opening, qty_in, qty_out = row["opening"] or ZERO, row["qty_in"] or ZERO, -(row["qty_out"] or ZERO)
        rows.append([row["item__sku"], row["item__name"], Unit(row["item__unit"]).label, opening, qty_in, qty_out,
                     opening + qty_in - qty_out])
    return ReportResult(
        columns=[Col("SKU"), Col("Item"), Col("Unit"), Col("Opening", "qty"), Col("In", "qty"), Col("Out", "qty"),
                 Col("Closing", "qty")],
        rows=rows,
        note="In = purchases, production output, transfers in, positive adjustments. "
             "Out = dispatches, consumption, transfers out, write-offs.",
    )


def production_report(company, start, end, fx_code="USD"):
    orders = (
        ProductionOrder.objects.filter(company=company, status=ProductionStatus.COMPLETED,
                                       completed_date__range=(start, end))
        .select_related("product", "batch", "sales_order")
        .order_by("completed_date", "id")
    )
    rows = [[po.completed_date, po.number, po.product.name, po.quantity,
             po.batch.batch_no if po.batch else "—", po.batch.expiry_date if po.batch else None,
             po.total_cost, po.unit_cost, po.sales_order.number if po.sales_order else "—"] for po in orders]
    return ReportResult(
        columns=[Col("Completed", "date"), Col("Production Order"), Col("Product"), Col("Qty", "qty"),
                 Col("Batch"), Col("Expiry", "date"), Col("Total Cost (PKR)", "pkr"), Col("Unit Cost (PKR)", "pkr"),
                 Col("For Order")],
        rows=rows,
        totals=["Total", "", "", column_total(rows, 3), "", None, column_total(rows, 6), "", ""] if rows else None,
    )


def stock_valuation(company, start, end, fx_code="USD"):
    rate = fx_rate(company, fx_code)
    items = items_with_stock(company).filter(is_active=True).order_by("category", "name")
    rows, total = [], ZERO
    for item in items:
        value = item.on_hand * item.avg_cost
        total += value
        rows.append([item.sku, item.name, item.get_category_display(), item.on_hand, item.get_unit_display(),
                     item.avg_cost, value, value / rate if rate else None])
    return ReportResult(
        columns=[Col("SKU"), Col("Item"), Col("Category"), Col("On Hand", "qty"), Col("Unit"),
                 Col("Avg Cost (PKR)", "pkr"), Col("Value (PKR)", "pkr"), Col(f"Value ({fx_code})", "fx", fx_code)],
        rows=rows,
        totals=["Total", "", "", "", "", "", total, total / rate if rate else None],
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
