"""Stock business logic. Every stock change in the ERP goes through ``post_movement``."""
import datetime
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, F, Max, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.currency import QTY_PLACES, round_qty
from core.exceptions import BusinessRuleError
from core.numbering import next_number
from core.utils import add_months

from .models import Batch, Item, MovementType, StockBalance, StockMovement

ZERO = Decimal("0")
COST_PLACES = Decimal("0.0001")
QTY_FIELD = DecimalField(max_digits=16, decimal_places=3)
VALUE_FIELD = DecimalField(max_digits=22, decimal_places=4)

# Incoming movements that bring their own cost and therefore move the weighted average.
COST_BEARING_TYPES = {
    MovementType.OPENING,
    MovementType.RECEIPT,
    MovementType.PRODUCTION_IN,
    MovementType.ADJUSTMENT,
}


def usable_stock_q(today=None):
    """Balances that may be sold/consumed: no batch, or batch not blocked and not expired."""
    today = today or timezone.localdate()
    return Q(batch__isnull=True) | (
        Q(batch__is_blocked=False) & (Q(batch__expiry_date__isnull=True) | Q(batch__expiry_date__gt=today))
    )


def _totals_by_item(queryset):
    rows = queryset.values("item_id").annotate(total=Sum("quantity"))
    return {row["item_id"]: row["total"] or ZERO for row in rows}


def on_hand_by_item(company, item_ids=None, warehouse=None):
    queryset = StockBalance.objects.filter(company=company)
    if item_ids is not None:
        queryset = queryset.filter(item_id__in=item_ids)
    if warehouse is not None:
        queryset = queryset.filter(warehouse=warehouse)
    return _totals_by_item(queryset)


def available_by_item(company, item_ids=None, warehouse=None):
    """Usable quantity per item (excludes expired and blocked batches). One query."""
    queryset = StockBalance.objects.filter(company=company, quantity__gt=0).filter(usable_stock_q())
    if item_ids is not None:
        queryset = queryset.filter(item_id__in=item_ids)
    if warehouse is not None:
        queryset = queryset.filter(warehouse=warehouse)
    return _totals_by_item(queryset)


def available_qty(company, item, warehouse=None):
    return available_by_item(company, [item.pk], warehouse).get(item.pk, ZERO)


def inventory_value(company):
    """Total stock value in PKR at weighted average cost."""
    result = StockBalance.objects.filter(company=company).aggregate(
        value=Coalesce(
            Sum(F("quantity") * F("item__avg_cost"), output_field=VALUE_FIELD),
            Value(ZERO),
            output_field=VALUE_FIELD,
        )
    )
    return Decimal(result["value"]).quantize(Decimal("0.01"))


def items_with_stock(company):
    """Item queryset annotated with ``on_hand`` (single grouped query)."""
    return Item.objects.filter(company=company).annotate(
        on_hand=Coalesce(Sum("balances__quantity"), Value(ZERO), output_field=QTY_FIELD)
    )


def low_stock_items(company):
    return (
        items_with_stock(company)
        .filter(is_active=True, reorder_level__gt=0, on_hand__lte=F("reorder_level"))
        .select_related("preferred_supplier")
        .order_by("category", "name")
    )


def dead_stock_items(company, days=None):
    days = days if days is not None else company.dead_stock_days
    cutoff = timezone.localdate() - datetime.timedelta(days=days)
    return (
        items_with_stock(company)
        .annotate(last_movement=Max("movements__date"))
        .filter(on_hand__gt=0)
        .filter(Q(last_movement__lt=cutoff) | Q(last_movement__isnull=True))
        .order_by("last_movement")
    )


def expiring_batches(company, within_days=None):
    """Batches with stock that are expired or expire within ``within_days``."""
    within_days = within_days if within_days is not None else company.expiry_alert_days
    limit = timezone.localdate() + datetime.timedelta(days=within_days)
    return (
        Batch.objects.filter(company=company, expiry_date__lte=limit)
        .annotate(on_hand=Coalesce(Sum("balances__quantity"), Value(ZERO), output_field=QTY_FIELD))
        .filter(on_hand__gt=0)
        .select_related("item")
        .order_by("expiry_date")
    )


def block_expired_batches(company=None):
    """Flag every expired batch as blocked so it can never be shipped. Returns count."""
    queryset = Batch.objects.filter(expiry_date__lte=timezone.localdate(), is_blocked=False)
    if company is not None:
        queryset = queryset.filter(company=company)
    return queryset.update(is_blocked=True, block_reason="Expired (auto-blocked)")


def default_expiry(company, item, mfg_date):
    months = item.shelf_life_months or company.batch_expiry_months
    return add_months(mfg_date, months)


def get_or_create_batch(company, item, batch_no="", mfg_date=None, expiry_date=None, user=None):
    mfg_date = mfg_date or timezone.localdate()
    if not batch_no:
        batch_no = next_number(company, "BATCH", "BT", on_date=mfg_date)
    batch, created = Batch.objects.get_or_create(
        company=company,
        item=item,
        batch_no=batch_no,
        defaults={
            "mfg_date": mfg_date,
            "expiry_date": expiry_date or default_expiry(company, item, mfg_date),
            "created_by": user,
        },
    )
    return batch


def post_movement(
    *,
    company,
    item,
    warehouse,
    quantity,
    movement_type,
    batch=None,
    unit_cost=None,
    reference="",
    note="",
    user=None,
    date=None,
):
    """Apply one stock change atomically and append it to the stock ledger.

    Locks the item row (for weighted-average cost) and the balance row (for
    the negative-stock check), so concurrent dispatches cannot oversell.
    """
    quantity = round_qty(quantity)
    if quantity == 0:
        raise BusinessRuleError("Quantity cannot be zero.")
    if warehouse.company_id != company.pk or (batch is not None and batch.company_id != company.pk):
        raise BusinessRuleError("Warehouse/batch does not belong to this company.")

    with transaction.atomic():
        item = Item.objects.select_for_update().get(pk=item.pk, company=company)
        balance, _ = StockBalance.objects.select_for_update().get_or_create(
            company=company, item=item, warehouse=warehouse, batch=batch, defaults={"quantity": ZERO}
        )
        if quantity < 0 and balance.quantity + quantity < 0:
            batch_text = f" (batch {batch})" if batch else ""
            raise BusinessRuleError(
                f"Not enough stock of {item.name} in {warehouse}{batch_text}: "
                f"available {balance.quantity.normalize():f}, required {(-quantity).normalize():f}."
            )

        if unit_cost is None:
            unit_cost = item.unit_cost
        unit_cost = Decimal(unit_cost)

        if quantity > 0 and movement_type in COST_BEARING_TYPES:
            on_hand = StockBalance.objects.filter(company=company, item=item).aggregate(total=Sum("quantity"))[
                "total"
            ] or ZERO
            on_hand = max(on_hand, ZERO)
            new_qty = on_hand + quantity
            item.avg_cost = (((on_hand * item.avg_cost) + (quantity * unit_cost)) / new_qty).quantize(COST_PLACES)
            item.save(update_fields=["avg_cost", "updated_at"])

        balance.quantity = balance.quantity + quantity
        balance.save(update_fields=["quantity", "updated_at"])

        return StockMovement.objects.create(
            company=company,
            created_by=user,
            date=date or timezone.localdate(),
            item=item,
            warehouse=warehouse,
            batch=batch,
            movement_type=movement_type,
            quantity=quantity,
            unit_cost=unit_cost,
            reference=reference,
            note=note,
        )


def allocate(company, item, warehouse, quantity, include_unusable=False):
    """Pick stock First-Expiry-First-Out. Returns [(batch_or_None, qty), ...].

    Expired and blocked batches are skipped unless ``include_unusable`` (used
    only for write-offs), so expired goods can never be shipped or consumed.
    """
    quantity = round_qty(quantity)
    balances = StockBalance.objects.filter(
        company=company, item=item, warehouse=warehouse, quantity__gt=0
    ).select_related("batch")
    if not include_unusable:
        balances = balances.filter(usable_stock_q())
    balances = balances.order_by(
        F("batch__expiry_date").asc(nulls_last=True), F("batch__mfg_date").asc(nulls_last=True), "id"
    )

    allocations, remaining = [], quantity
    for balance in balances:
        take = min(balance.quantity, remaining)
        allocations.append((balance.batch, take))
        remaining -= take
        if remaining <= 0:
            break
    if remaining > 0:
        usable = (quantity - remaining).quantize(QTY_PLACES)
        raise BusinessRuleError(
            f"Not enough usable stock of {item.name} in {warehouse}: required {quantity.normalize():f}, "
            f"usable {usable.normalize():f}. Expired and blocked batches are excluded."
        )
    return allocations


def issue_stock(*, company, item, warehouse, quantity, movement_type, reference, user=None, date=None, batch=None, note=""):
    """Take stock out (FEFO unless a batch is given). Returns the created movements."""
    with transaction.atomic():
        if batch is not None:
            if not batch.is_usable and movement_type != MovementType.ADJUSTMENT:
                raise BusinessRuleError(f"Batch {batch} is expired or blocked and cannot be used.")
            allocations = [(batch, round_qty(quantity))]
        else:
            allocations = allocate(
                company, item, warehouse, quantity, include_unusable=movement_type == MovementType.ADJUSTMENT
            )
        return [
            post_movement(
                company=company,
                item=item,
                warehouse=warehouse,
                quantity=-alloc_qty,
                movement_type=movement_type,
                batch=alloc_batch,
                reference=reference,
                note=note,
                user=user,
                date=date,
            )
            for alloc_batch, alloc_qty in allocations
        ]


def movements_cost(movements):
    """Absolute PKR value of a list of (outgoing) movements."""
    return sum((abs(m.quantity) * m.unit_cost for m in movements), ZERO)


def adjust_stock(*, company, item, warehouse, quantity, movement_type, user, unit_cost=None, batch_no="",
                 mfg_date=None, expiry_date=None, note="", date=None):
    reference = next_number(company, "ADJ", "ADJ", on_date=date)
    with transaction.atomic():
        if quantity > 0:
            batch = None
            if item.track_batches:
                batch = get_or_create_batch(company, item, batch_no, mfg_date, expiry_date, user)
            post_movement(
                company=company, item=item, warehouse=warehouse, quantity=quantity, movement_type=movement_type,
                batch=batch, unit_cost=unit_cost, reference=reference, note=note, user=user, date=date,
            )
        else:
            batch = None
            if batch_no:
                batch = Batch.objects.filter(company=company, item=item, batch_no=batch_no).first()
                if batch is None:
                    raise BusinessRuleError(f"Batch {batch_no} not found for {item.name}.")
            issue_stock(
                company=company, item=item, warehouse=warehouse, quantity=-quantity,
                movement_type=MovementType.ADJUSTMENT, reference=reference, user=user, batch=batch, note=note,
                date=date,
            )
    return reference


def transfer_stock(*, company, item, from_warehouse, to_warehouse, quantity, user, batch=None, note=""):
    if from_warehouse == to_warehouse:
        raise BusinessRuleError("Source and destination warehouse must be different.")
    reference = next_number(company, "TRF", "TRF")
    with transaction.atomic():
        outgoing = issue_stock(
            company=company, item=item, warehouse=from_warehouse, quantity=quantity,
            movement_type=MovementType.TRANSFER_OUT, reference=reference, user=user, batch=batch, note=note,
        )
        for movement in outgoing:
            post_movement(
                company=company, item=item, warehouse=to_warehouse, quantity=-movement.quantity,
                movement_type=MovementType.TRANSFER_IN, batch=movement.batch, unit_cost=movement.unit_cost,
                reference=reference, note=note, user=user,
            )
    return reference
