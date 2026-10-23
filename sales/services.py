"""Sales order lifecycle: confirm → (produce) → dispatch → invoice."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.currency import round_money, round_qty, to_base
from core.exceptions import BusinessRuleError
from core.rates import get_rate
from finance.models import LedgerEntry, LedgerEntryType
from finance.services import post_ledger_entry
from inventory.models import MovementType, Warehouse
from inventory.services import available_by_item, issue_stock
from notifications import events
from production.models import BillOfMaterials, ProductionOrder, ProductionStatus
from production.services import create_production_order, reserved_components

from .models import DeliveryLine, DeliveryNote, SalesInvoice, SalesInvoiceLine, SalesOrder, SalesOrderStatus

ZERO = Decimal("0")
OPEN_STATUSES = (SalesOrderStatus.CONFIRMED, SalesOrderStatus.PARTIAL, SalesOrderStatus.ON_HOLD)


def default_warehouse(company):
    warehouse = Warehouse.objects.filter(company=company, is_active=True).first()
    if warehouse is None:
        raise BusinessRuleError("Create a warehouse first (Inventory → Warehouses).")
    return warehouse


def recalculate_total(order):
    order.total = round_money(sum((line.line_total for line in order.lines.all()), ZERO))
    order.save(update_fields=["total", "updated_at"])


def fill_exchange_rate(order):
    """Use the order-date rate when the user left it blank (rate is per day the order was received)."""
    if order.exchange_rate is None:
        order.exchange_rate = get_rate(order.company, order.currency, order.order_date)
        order.save(update_fields=["exchange_rate", "updated_at"])


def customer_receivable_pkr(customer):
    totals = LedgerEntry.objects.filter(company_id=customer.company_id, customer=customer).aggregate(
        debit=Sum("debit_pkr"), credit=Sum("credit_pkr")
    )
    return (totals["debit"] or ZERO) - (totals["credit"] or ZERO)


def open_demand_by_item(company, item_ids, exclude_order=None):
    """Quantity still to be shipped on other open orders (stock already promised)."""
    from .models import SalesOrderLine

    lines = SalesOrderLine.objects.filter(
        order__company=company, order__status__in=OPEN_STATUSES, item_id__in=item_ids
    )
    if exclude_order is not None:
        lines = lines.exclude(order=exclude_order)
    rows = lines.values("item_id").annotate(qty=Sum(F("quantity") - F("delivered_qty")))
    return {row["item_id"]: row["qty"] or ZERO for row in rows}


def planned_production_by_item(company, item_ids):
    rows = (
        ProductionOrder.objects.filter(company=company, status=ProductionStatus.DRAFT, product_id__in=item_ids)
        .values("product_id")
        .annotate(qty=Sum("quantity"))
    )
    return {row["product_id"]: row["qty"] or ZERO for row in rows}


def plan_production_for_order(order, user):
    """Auto-create production orders for finished goods we don't have (net of other orders)."""
    if ProductionOrder.objects.filter(sales_order=order, status=ProductionStatus.DRAFT).exists():
        return []
    lines = list(order.lines.select_related("item"))
    item_ids = [line.item_id for line in lines]
    boms = set(
        BillOfMaterials.objects.filter(company=order.company, product_id__in=item_ids, is_active=True)
        .values_list("product_id", flat=True)
    )
    available = available_by_item(order.company, item_ids)
    promised = open_demand_by_item(order.company, item_ids, exclude_order=order)
    planned = planned_production_by_item(order.company, item_ids)
    warehouse = order.warehouse or default_warehouse(order.company)

    created = []
    for line in lines:
        if line.item_id not in boms:
            continue
        free_stock = available.get(line.item_id, ZERO) + planned.get(line.item_id, ZERO) - promised.get(line.item_id, ZERO)
        shortfall = line.remaining_qty - max(free_stock, ZERO)
        if shortfall > 0:
            created.append(
                create_production_order(
                    company=order.company,
                    product=line.item,
                    quantity=shortfall,
                    warehouse=warehouse,
                    user=user,
                    sales_order=order,
                    notes=f"Auto-created on confirmation of {order.number}",
                )
            )
    return created


@transaction.atomic
def confirm_order(order, user):
    """Lock the exchange rate, check credit limit, plan production, notify the customer."""
    order = SalesOrder.objects.select_for_update().select_related("customer").get(pk=order.pk, company=order.company)
    if order.status != SalesOrderStatus.DRAFT:
        raise BusinessRuleError(f"{order} is already {order.get_status_display().lower()}.")
    if not order.lines.exists():
        raise BusinessRuleError("Add at least one line before confirming.")
    if order.exchange_rate is None:
        order.exchange_rate = get_rate(order.company, order.currency, order.order_date)
    recalculate_total(order)

    order.status = SalesOrderStatus.CONFIRMED
    order.confirmed_at = timezone.now()
    customer = order.customer
    if customer.credit_limit > 0:
        exposure = customer_receivable_pkr(customer) + to_base(order.total, order.exchange_rate)
        if exposure > customer.credit_limit:
            order.status = SalesOrderStatus.ON_HOLD
            order.hold_reason = f"Credit limit exceeded (exposure ₨ {exposure:,.0f} > limit ₨ {customer.credit_limit:,.0f})"
    order.save(update_fields=["status", "confirmed_at", "exchange_rate", "hold_reason", "updated_at"])

    production_orders = plan_production_for_order(order, user)
    events.order_confirmed(order)
    return order, production_orders


def hold_order(order, reason):
    if order.status not in (SalesOrderStatus.CONFIRMED, SalesOrderStatus.PARTIAL):
        raise BusinessRuleError("Only confirmed orders can be put on hold.")
    order.status = SalesOrderStatus.ON_HOLD
    order.hold_reason = reason or "On hold"
    order.save(update_fields=["status", "hold_reason", "updated_at"])


def release_hold(order):
    if order.status != SalesOrderStatus.ON_HOLD:
        raise BusinessRuleError("Order is not on hold.")
    has_deliveries = order.deliveries.exists()
    order.status = SalesOrderStatus.PARTIAL if has_deliveries else SalesOrderStatus.CONFIRMED
    order.hold_reason = ""
    order.save(update_fields=["status", "hold_reason", "updated_at"])


@transaction.atomic
def cancel_order(order):
    if order.status in (SalesOrderStatus.DELIVERED, SalesOrderStatus.CANCELLED):
        raise BusinessRuleError(f"A {order.get_status_display().lower()} order cannot be cancelled.")
    if order.deliveries.exists():
        raise BusinessRuleError("This order already has dispatches; it cannot be cancelled.")
    order.status = SalesOrderStatus.CANCELLED
    order.save(update_fields=["status", "updated_at"])
    ProductionOrder.objects.filter(sales_order=order, status=ProductionStatus.DRAFT).update(
        status=ProductionStatus.CANCELLED
    )


@transaction.atomic
def dispatch_order(order, *, warehouse, quantities, user, date=None, packages=0, gross_weight_kg=ZERO,
                   net_weight_kg=ZERO, vehicle_or_container="", notes=""):
    """Ship goods (FEFO, expired batches blocked), create the delivery note and invoice.

    ``quantities`` maps sales-order-line id → quantity to ship now.
    """
    date = date or timezone.localdate()
    order = SalesOrder.objects.select_for_update().select_related("customer").get(pk=order.pk, company=order.company)
    if not order.can_dispatch:
        raise BusinessRuleError(f"{order} is {order.get_status_display().lower()} and cannot be dispatched.")
    if warehouse.company_id != order.company_id:
        raise BusinessRuleError("Invalid warehouse.")

    lines = {line.pk: line for line in order.lines.select_related("item")}
    to_ship = []
    for line_id, quantity in quantities.items():
        quantity = round_qty(quantity)
        if quantity <= 0:
            continue
        line = lines.get(int(line_id))
        if line is None:
            raise BusinessRuleError("Invalid order line.")
        if quantity > line.remaining_qty:
            raise BusinessRuleError(f"{line.item.name}: only {line.remaining_qty.normalize():f} left to dispatch.")
        to_ship.append((line, quantity))
    if not to_ship:
        raise BusinessRuleError("Enter a quantity to dispatch for at least one line.")

    delivery = DeliveryNote.objects.create(
        company=order.company,
        created_by=user,
        sales_order=order,
        date=date,
        warehouse=warehouse,
        packages=packages,
        gross_weight_kg=gross_weight_kg,
        net_weight_kg=net_weight_kg or sum((line.item.net_weight_kg * qty for line, qty in to_ship), ZERO),
        vehicle_or_container=vehicle_or_container,
        notes=notes,
    )
    for line, quantity in to_ship:
        movements = issue_stock(
            company=order.company,
            item=line.item,
            warehouse=warehouse,
            quantity=quantity,
            movement_type=MovementType.SALES_DISPATCH,
            reference=delivery.number,
            user=user,
            date=date,
        )
        DeliveryLine.objects.bulk_create(
            [
                DeliveryLine(
                    delivery=delivery,
                    order_line=line,
                    item=line.item,
                    batch=movement.batch,
                    quantity=-movement.quantity,
                    unit_cost=movement.unit_cost,
                )
                for movement in movements
            ]
        )
        line.delivered_qty += quantity
        line.save(update_fields=["delivered_qty"])

    fully_shipped = all(line.remaining_qty <= 0 for line in lines.values())
    order.status = SalesOrderStatus.DELIVERED if fully_shipped else SalesOrderStatus.PARTIAL
    order.save(update_fields=["status", "updated_at"])

    create_invoice(delivery, user)
    events.order_dispatched(order, delivery)
    return delivery


def create_invoice(delivery, user):
    """Invoice exactly what was shipped, at the order's locked rate; post to customer ledger."""
    order = delivery.sales_order
    customer = order.customer
    invoice = SalesInvoice.objects.create(
        company=delivery.company,
        created_by=user,
        customer=customer,
        sales_order=order,
        delivery=delivery,
        date=delivery.date,
        due_date=delivery.date + datetime.timedelta(days=customer.payment_terms_days),
        currency=order.currency,
        exchange_rate=order.exchange_rate,
    )
    invoice_lines = []
    for delivery_line in delivery.lines.select_related("order_line", "item", "batch"):
        line_total = round_money(delivery_line.quantity * delivery_line.order_line.unit_price)
        invoice_lines.append(
            SalesInvoiceLine(
                invoice=invoice,
                item=delivery_line.item,
                description=delivery_line.order_line.description,
                batch=delivery_line.batch,
                quantity=delivery_line.quantity,
                unit_price=delivery_line.order_line.unit_price,
                line_total=line_total,
                line_total_pkr=to_base(line_total, order.exchange_rate),
                cost_pkr=round_money(delivery_line.quantity * delivery_line.unit_cost),
            )
        )
    SalesInvoiceLine.objects.bulk_create(invoice_lines)
    invoice.total = sum((line.line_total for line in invoice_lines), ZERO)
    invoice.total_pkr = sum((line.line_total_pkr for line in invoice_lines), ZERO)
    invoice.cost_pkr = sum((line.cost_pkr for line in invoice_lines), ZERO)
    invoice.save(update_fields=["total", "total_pkr", "cost_pkr", "updated_at"])
    post_ledger_entry(
        company=delivery.company,
        party=customer,
        date=invoice.date,
        entry_type=LedgerEntryType.INVOICE,
        reference=invoice.number,
        description=f"Order {order.number} / {delivery.number}",
        currency=invoice.currency,
        exchange_rate=invoice.exchange_rate,
        debit=invoice.total,
        user=user,
    )
    return invoice


def requirement_analysis(order):
    """Finished-goods and component requirement vs *free* stock for the open quantity.

    Free stock = usable stock minus what other open orders are promised and
    what other planned production orders will consume, so two orders never
    both count on the same sticks. Finished goods short of stock are exploded
    through their active BOM; a finished item without a BOM is treated as a
    traded item to be purchased.
    """
    company = order.company
    lines = list(order.lines.select_related("item"))
    product_ids = [line.item_id for line in lines]
    boms = {
        bom.product_id: bom
        for bom in BillOfMaterials.objects.filter(company=company, product_id__in=product_ids, is_active=True)
        .prefetch_related("lines__component")
    }
    finished_stock = available_by_item(company, product_ids)
    promised = open_demand_by_item(company, product_ids, exclude_order=order)

    finished_rows, needs, items = [], defaultdict(Decimal), {}
    for line in lines:
        open_qty = max(line.remaining_qty, ZERO) if order.status != SalesOrderStatus.CANCELLED else ZERO
        stock = max(finished_stock.get(line.item_id, ZERO) - promised.get(line.item_id, ZERO), ZERO)
        to_produce = max(open_qty - stock, ZERO)
        bom = boms.get(line.item_id)
        finished_rows.append(
            {"line": line, "open_qty": open_qty, "available": stock, "to_produce": to_produce, "bom": bom}
        )
        if to_produce <= 0:
            continue
        if bom is None:
            needs[line.item_id] += to_produce
            items[line.item_id] = line.item
            continue
        for bom_line in bom.lines.all():
            needs[bom_line.component_id] += bom_line.quantity * to_produce / bom.output_quantity
            items[bom_line.component_id] = bom_line.component

    component_stock = available_by_item(company, list(needs))
    reserved = reserved_components(company, exclude_sales_order=order)
    component_rows = []
    for item_id, required in needs.items():
        item = items[item_id]
        required = round_qty(required)
        stock = round_qty(max(component_stock.get(item_id, ZERO) - reserved.get(item_id, ZERO), ZERO))
        shortage = max(required - stock, ZERO)
        component_rows.append(
            {
                "item": item,
                "required": required,
                "available": stock,
                "shortage": shortage,
                "unit_cost": item.unit_cost,
                "required_amount": round_money(required * item.unit_cost),
                "shortage_amount": round_money(shortage * item.unit_cost),
            }
        )
    component_rows.sort(key=lambda row: row["item"].name)
    return {
        "finished": finished_rows,
        "components": component_rows,
        "required_total": sum((row["required_amount"] for row in component_rows), ZERO),
        "shortage_total": sum((row["shortage_amount"] for row in component_rows), ZERO),
        "has_shortage": any(row["shortage"] > 0 for row in component_rows),
        "needs_production": any(row["to_produce"] > 0 for row in finished_rows),
    }


def create_purchase_orders_for_shortage(order, user):
    from purchasing.services import create_draft_purchase_orders

    analysis = requirement_analysis(order)
    needs = [(row["item"], row["shortage"]) for row in analysis["components"] if row["shortage"] > 0]
    if not needs:
        raise BusinessRuleError("There is no shortage for this order.")
    return create_draft_purchase_orders(
        company=order.company,
        user=user,
        needs=needs,
        warehouse=order.warehouse,
        sales_order=order,
        note=f"Shortage for sales order {order.number}",
    )
