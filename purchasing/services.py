"""Purchase order lifecycle: draft → ordered (rate locked) → received (stock + payable)."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.currency import BASE_CURRENCY, round_money, round_qty, to_base
from core.exceptions import BusinessRuleError
from core.rates import get_rate
from finance.models import LedgerEntryType
from finance.services import post_ledger_entry
from inventory.models import MovementType, Warehouse
from inventory.services import get_or_create_batch, low_stock_items, post_movement
from notifications import events

from .models import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine, PurchaseOrderStatus

ZERO = Decimal("0")
PRICE_PLACES = Decimal("0.0001")


def recalculate_total(order):
    order.total = round_money(sum((line.line_total for line in order.lines.all()), ZERO))
    order.save(update_fields=["total", "updated_at"])


@transaction.atomic
def send_order(order, user):
    """DRAFT → ORDERED: lock the exchange rate and expected date, notify the supplier."""
    order = PurchaseOrder.objects.select_for_update().select_related("supplier").get(pk=order.pk, company=order.company)
    if order.status != PurchaseOrderStatus.DRAFT:
        raise BusinessRuleError(f"{order} is already {order.get_status_display().lower()}.")
    if not order.lines.exists():
        raise BusinessRuleError("Add at least one line first.")
    if order.exchange_rate is None:
        order.exchange_rate = get_rate(order.company, order.currency, order.order_date)
    if order.expected_date is None:
        order.expected_date = order.order_date + datetime.timedelta(days=order.supplier.lead_time_days)
    recalculate_total(order)
    order.status = PurchaseOrderStatus.ORDERED
    order.save(update_fields=["status", "exchange_rate", "expected_date", "updated_at"])
    events.purchase_order_sent(order)
    return order


def cancel_order(order):
    if order.status not in (PurchaseOrderStatus.DRAFT, PurchaseOrderStatus.ORDERED):
        raise BusinessRuleError("Only draft or ordered POs with no receipts can be cancelled.")
    if order.receipts.exists():
        raise BusinessRuleError("Goods were already received against this PO.")
    order.status = PurchaseOrderStatus.CANCELLED
    order.save(update_fields=["status", "updated_at"])


@transaction.atomic
def receive_goods(order, *, warehouse, lines, user, date=None, supplier_invoice_no="", notes=""):
    """Post a GRN. ``lines``: [{"line_id", "quantity", "batch_no", "mfg_date", "expiry_date"}].

    Stock is valued at PO price × locked PO rate (PKR) and the supplier ledger
    is credited with the bill amount.
    """
    date = date or timezone.localdate()
    order = PurchaseOrder.objects.select_for_update().select_related("supplier").get(pk=order.pk, company=order.company)
    if not order.can_receive:
        raise BusinessRuleError(f"{order} is {order.get_status_display().lower()}; send it before receiving.")
    if warehouse.company_id != order.company_id:
        raise BusinessRuleError("Invalid warehouse.")

    order_lines = {line.pk: line for line in order.lines.select_related("item")}
    to_receive = []
    for entry in lines:
        quantity = round_qty(entry.get("quantity") or 0)
        if quantity <= 0:
            continue
        line = order_lines.get(int(entry["line_id"]))
        if line is None:
            raise BusinessRuleError("Invalid PO line.")
        if quantity > line.remaining_qty:
            raise BusinessRuleError(f"{line.item.name}: only {line.remaining_qty.normalize():f} pending on this PO.")
        to_receive.append((line, quantity, entry))
    if not to_receive:
        raise BusinessRuleError("Enter a received quantity for at least one line.")

    receipt = GoodsReceipt.objects.create(
        company=order.company,
        created_by=user,
        purchase_order=order,
        supplier=order.supplier,
        date=date,
        warehouse=warehouse,
        supplier_invoice_no=supplier_invoice_no,
        currency=order.currency,
        exchange_rate=order.exchange_rate,
        due_date=date + datetime.timedelta(days=order.supplier.payment_terms_days),
        notes=notes,
    )
    total = ZERO
    for line, quantity, entry in to_receive:
        batch = None
        if line.item.track_batches:
            batch = get_or_create_batch(
                order.company, line.item, (entry.get("batch_no") or "").strip(),
                entry.get("mfg_date") or date, entry.get("expiry_date"), user,
            )
        unit_cost_pkr = (line.unit_price * order.exchange_rate).quantize(PRICE_PLACES)
        post_movement(
            company=order.company,
            item=line.item,
            warehouse=warehouse,
            quantity=quantity,
            movement_type=MovementType.RECEIPT,
            batch=batch,
            unit_cost=unit_cost_pkr,
            reference=receipt.number,
            note=f"PO {order.number}",
            user=user,
            date=date,
        )
        GoodsReceiptLine.objects.create(
            receipt=receipt,
            order_line=line,
            item=line.item,
            batch=batch,
            quantity=quantity,
            unit_price=line.unit_price,
            unit_cost_pkr=unit_cost_pkr,
        )
        line.received_qty += quantity
        line.save(update_fields=["received_qty"])
        total += quantity * line.unit_price

    receipt.total = round_money(total)
    receipt.total_pkr = to_base(receipt.total, receipt.exchange_rate)
    receipt.save(update_fields=["total", "total_pkr", "updated_at"])
    post_ledger_entry(
        company=order.company,
        party=order.supplier,
        date=date,
        entry_type=LedgerEntryType.BILL,
        reference=receipt.number,
        description=f"PO {order.number}" + (f" / Inv {supplier_invoice_no}" if supplier_invoice_no else ""),
        currency=receipt.currency,
        exchange_rate=receipt.exchange_rate,
        credit=receipt.total,
        user=user,
    )
    fully_received = all(line.remaining_qty <= 0 for line in order_lines.values())
    order.status = PurchaseOrderStatus.RECEIVED if fully_received else PurchaseOrderStatus.PARTIAL
    order.save(update_fields=["status", "updated_at"])
    return receipt


def _price_in_currency(company, item, currency):
    rate = get_rate(company, currency)
    return (item.standard_cost / rate).quantize(PRICE_PLACES)


@transaction.atomic
def create_draft_purchase_orders(*, company, user, needs, warehouse=None, sales_order=None, note=""):
    """Group (item, qty) needs by preferred supplier into draft POs.

    Returns (purchase_orders, items_without_supplier).
    """
    by_supplier, unassigned = defaultdict(list), []
    for item, quantity in needs:
        if item.preferred_supplier_id and item.preferred_supplier.is_active:
            by_supplier[item.preferred_supplier].append((item, round_qty(quantity)))
        else:
            unassigned.append(item)

    if warehouse is None:
        warehouse = Warehouse.objects.filter(company=company, is_active=True).first()
    today = timezone.localdate()
    orders = []
    for supplier, supplier_needs in by_supplier.items():
        currency = supplier.currency
        try:
            prices = {item.pk: _price_in_currency(company, item, currency) for item, _ in supplier_needs}
        except BusinessRuleError:
            # No rate for the supplier's currency yet: raise the PO in PKR rather than fail.
            currency = BASE_CURRENCY
            prices = {item.pk: item.standard_cost for item, _ in supplier_needs}
        order = PurchaseOrder.objects.create(
            company=company,
            created_by=user,
            supplier=supplier,
            order_date=today,
            currency=currency,
            warehouse=warehouse,
            sales_order=sales_order,
            notes=note,
        )
        PurchaseOrderLine.objects.bulk_create(
            [
                PurchaseOrderLine(order=order, item=item, quantity=quantity, unit_price=prices[item.pk])
                for item, quantity in supplier_needs
            ]
        )
        recalculate_total(order)
        orders.append(order)
    return orders, unassigned


def reorder_suggestions(company):
    """Low-stock items with a suggested order quantity (reorder qty, or back up to 2× level)."""
    from .models import PurchaseOrderLine as Line

    items = list(low_stock_items(company))
    on_order = {}
    rows = (
        Line.objects.filter(
            order__company=company,
            order__status__in=[PurchaseOrderStatus.DRAFT, PurchaseOrderStatus.ORDERED, PurchaseOrderStatus.PARTIAL],
            item__in=items,
        )
        .values_list("item_id", "quantity", "received_qty")
    )
    for item_id, quantity, received in rows:
        on_order[item_id] = on_order.get(item_id, ZERO) + quantity - received
    suggestions = []
    for item in items:
        pending = on_order.get(item.pk, ZERO)
        suggested = item.reorder_qty or (item.reorder_level * 2 - item.on_hand)
        suggested = max(suggested - pending, ZERO)
        suggestions.append({"item": item, "on_order": pending, "suggested": round_qty(suggested)})
    return suggestions
