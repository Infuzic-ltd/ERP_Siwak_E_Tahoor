"""Business events → customer / supplier / team messages."""
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from core.templatetags.erp_tags import money, qty

from .services import notify


def _party_contacts(party):
    return {"whatsapp": [party.whatsapp or party.phone], "emails": [party.email]}


def _team(company):
    return {"whatsapp": company.team_whatsapp_list, "emails": company.team_email_list}


def order_confirmed(order):
    lines = ", ".join(f"{line.item.name} × {qty(line.quantity)}" for line in order.lines.select_related("item"))
    message = (
        f"Dear {order.customer.name},\n"
        f"Your order {order.number} has been confirmed.\n"
        f"Items: {lines}\n"
        f"Total: {money(order.total, order.currency)}\n"
        f"Thank you for choosing {order.company.name}."
    )
    notify(order.company, "ORDER_CONFIRMED", message, subject=f"Order {order.number} confirmed",
           **_party_contacts(order.customer))
    if order.hold_reason:
        notify(order.company, "ORDER_ON_HOLD", f"Order {order.number} ({order.customer}) is ON HOLD: {order.hold_reason}",
               **_team(order.company))


def order_received(order):
    message = (
        f"New order received: {order.number} from {order.customer.name} "
        f"via {order.get_source_display()} — {money(order.total, order.currency)}."
    )
    notify(order.company, "NEW_ORDER", message, subject=f"New order {order.number}", **_team(order.company))


def order_dispatched(order, delivery):
    message = (
        f"Dear {order.customer.name},\n"
        f"Your order {order.number} has been dispatched (delivery note {delivery.number}).\n"
        f"We will share tracking details shortly. — {order.company.name}"
    )
    notify(order.company, "ORDER_DISPATCHED", message, subject=f"Order {order.number} dispatched",
           **_party_contacts(order.customer))
    notify(order.company, "SHIPMENT_READY",
           f"Shipment ready: {delivery.number} for {order.customer.name} (order {order.number}).",
           **_team(order.company))


def shipment_status_changed(shipment, event):
    order = shipment.sales_order
    message = (
        f"Dear {order.customer.name},\n"
        f"Shipment {shipment.number} for order {order.number} is now: {event.get_status_display()}"
        + (f" ({event.location})" if event.location else "")
        + ".\n"
        f"Track it here: {shipment.public_url}\n— {shipment.company.name}"
    )
    notify(shipment.company, f"SHIPMENT_{event.status}", message, subject=f"Shipment {shipment.number} update",
           **_party_contacts(order.customer))


def payment_received(payment):
    message = (
        f"Dear {payment.customer.name},\n"
        f"We have received your payment of {money(payment.amount, payment.currency)} (ref {payment.number}). "
        f"Thank you! — {payment.company.name}"
    )
    notify(payment.company, "PAYMENT_RECEIVED", message, subject="Payment received",
           **_party_contacts(payment.customer))


def purchase_order_sent(order):
    lines = ", ".join(f"{line.item.name} × {qty(line.quantity)}" for line in order.lines.select_related("item"))
    message = (
        f"Dear {order.supplier.name},\n"
        f"Please find our purchase order {order.number}: {lines}.\n"
        f"Total {money(order.total, order.currency)}. Expected delivery: {order.expected_date:%d %b %Y}.\n"
        f"— {order.company.name}"
    )
    notify(order.company, "PO_SENT", message, subject=f"Purchase Order {order.number}",
           **_party_contacts(order.supplier))


def payment_due_alert(company):
    """Team alert listing overdue customer invoices."""
    from finance.models import PaymentStatus
    from sales.models import SalesInvoice

    overdue = list(
        SalesInvoice.objects.filter(company=company, due_date__lt=timezone.localdate())
        .exclude(payment_status=PaymentStatus.PAID)
        .select_related("customer")
        .order_by("due_date")[:20]
    )
    if not overdue:
        return 0
    lines = "\n".join(
        f"• {inv.number} {inv.customer.name}: {money(inv.outstanding, inv.currency)} (due {inv.due_date:%d %b})"
        for inv in overdue
    )
    notify(company, "PAYMENT_DUE", f"Payment due — overdue invoices:\n{lines}", subject="Overdue invoices",
           **_team(company))
    return len(overdue)


def daily_report(company, day=None):
    """Owner's daily sales & profit summary on WhatsApp/email."""
    from finance.models import Expense, Payment, PaymentDirection
    from inventory.services import expiring_batches, low_stock_items
    from sales.models import SalesInvoice, SalesOrder

    day = day or timezone.localdate()
    invoices = SalesInvoice.objects.filter(company=company, date=day).aggregate(
        revenue=Sum("total_pkr"), cost=Sum("cost_pkr")
    )
    revenue = invoices["revenue"] or Decimal("0")
    gross_profit = revenue - (invoices["cost"] or Decimal("0"))
    received = Payment.objects.filter(company=company, date=day, direction=PaymentDirection.IN).aggregate(
        total=Sum("amount_pkr")
    )["total"] or Decimal("0")
    expenses = Expense.objects.filter(company=company, date=day).aggregate(total=Sum("amount_pkr"))["total"] or Decimal("0")
    new_orders = SalesOrder.objects.filter(company=company, order_date=day).count()
    message = (
        f"📊 {company.name} — Daily Report {day:%d %b %Y}\n"
        f"New orders: {new_orders}\n"
        f"Sales invoiced: {money(revenue)}\n"
        f"Gross profit: {money(gross_profit)}\n"
        f"Cash received: {money(received)}\n"
        f"Expenses: {money(expenses)}\n"
        f"Low-stock items: {low_stock_items(company).count()}\n"
        f"Batches expiring ≤{company.expiry_alert_days}d: {expiring_batches(company).count()}"
    )
    owner_numbers = [company.owner_whatsapp] if company.owner_whatsapp else []
    notify(company, "DAILY_REPORT", message, whatsapp=owner_numbers, emails=company.team_email_list,
           subject=f"Daily report {day:%d %b %Y}")
    return message
