import math
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.currency import round_money, round_qty
from core.exceptions import BusinessRuleError
from inventory.models import MovementType
from inventory.services import available_by_item, get_or_create_batch, issue_stock, movements_cost, post_movement

from .models import BillOfMaterials, ProductionOrder, ProductionStatus

ZERO = Decimal("0")


def active_bom(company, product):
    return (
        BillOfMaterials.objects.filter(company=company, product=product, is_active=True)
        .prefetch_related("lines__component")
        .first()
    )


def component_requirements(bom, quantity):
    """[(component, required_qty)] to make ``quantity`` units of the BOM product."""
    return [
        (line.component, round_qty(line.quantity * Decimal(quantity) / bom.output_quantity))
        for line in bom.lines.select_related("component")
    ]


def production_capacity(company, bom, warehouse=None):
    """How many units can be produced from current usable stock; lowest component wins."""
    lines = list(bom.lines.select_related("component"))
    available = available_by_item(company, [line.component_id for line in lines], warehouse)
    rows = []
    for line in lines:
        per_unit = line.quantity / bom.output_quantity
        stock = available.get(line.component_id, ZERO)
        max_units = math.floor(stock / per_unit) if per_unit > 0 else None
        rows.append(
            {
                "component": line.component,
                "per_unit": per_unit,
                "available": stock,
                "value": stock * line.component.unit_cost,
                "max_units": max_units,
            }
        )
    limits = [row for row in rows if row["max_units"] is not None]
    bottleneck = min(limits, key=lambda row: row["max_units"]) if limits else None
    return {
        "rows": rows,
        "max_units": bottleneck["max_units"] if bottleneck else 0,
        "bottleneck": bottleneck["component"] if bottleneck else None,
    }


def reserved_components(company, exclude_sales_order=None):
    """Components that planned (not yet completed) production orders will consume: {item_id: qty}."""
    orders = (
        ProductionOrder.objects.filter(company=company, status=ProductionStatus.DRAFT)
        .select_related("bom")
        .prefetch_related("bom__lines")
    )
    if exclude_sales_order is not None:
        orders = orders.exclude(sales_order=exclude_sales_order)
    reserved = {}
    for order in orders:
        for line in order.bom.lines.all():
            need = line.quantity * order.quantity / order.bom.output_quantity
            reserved[line.component_id] = reserved.get(line.component_id, ZERO) + need
    return reserved


def create_production_order(*, company, product, quantity, warehouse, user, sales_order=None, notes=""):
    bom = active_bom(company, product)
    if bom is None:
        raise BusinessRuleError(f"{product.name} has no active Bill of Materials.")
    return ProductionOrder.objects.create(
        company=company,
        created_by=user,
        product=product,
        bom=bom,
        quantity=round_qty(quantity),
        warehouse=warehouse,
        sales_order=sales_order,
        notes=notes,
    )


def complete_production(order, user, date=None):
    """Consume components (FEFO, expired stock excluded) and receive the finished batch.

    The new batch gets manufacturing date = completion date and expiry = date +
    shelf life (company default 6 months). All-or-nothing: any shortage rolls back.
    """
    date = date or timezone.localdate()
    with transaction.atomic():
        order = ProductionOrder.objects.select_for_update().select_related("product", "bom", "warehouse").get(
            pk=order.pk, company=order.company
        )
        if order.status != ProductionStatus.DRAFT:
            raise BusinessRuleError(f"{order.number} is already {order.get_status_display().lower()}.")
        if order.quantity <= 0:
            raise BusinessRuleError("Production quantity must be greater than zero.")

        total_cost = ZERO
        for component, required in component_requirements(order.bom, order.quantity):
            if required <= 0:
                continue
            movements = issue_stock(
                company=order.company,
                item=component,
                warehouse=order.warehouse,
                quantity=required,
                movement_type=MovementType.PRODUCTION_OUT,
                reference=order.number,
                user=user,
                date=date,
            )
            total_cost += movements_cost(movements)

        batch = None
        if order.product.track_batches:
            batch = get_or_create_batch(order.company, order.product, mfg_date=date, user=user)
        post_movement(
            company=order.company,
            item=order.product,
            warehouse=order.warehouse,
            quantity=order.quantity,
            movement_type=MovementType.PRODUCTION_IN,
            batch=batch,
            unit_cost=total_cost / order.quantity,
            reference=order.number,
            user=user,
            date=date,
        )
        order.status = ProductionStatus.COMPLETED
        order.completed_date = date
        order.batch = batch
        order.total_cost = round_money(total_cost)
        order.save(update_fields=["status", "completed_date", "batch", "total_cost", "updated_at"])
    return order


def cancel_production(order):
    if order.status != ProductionStatus.DRAFT:
        raise BusinessRuleError("Only planned production orders can be cancelled.")
    order.status = ProductionStatus.CANCELLED
    order.save(update_fields=["status", "updated_at"])
