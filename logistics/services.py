from django.db import transaction
from django.utils import timezone

from core.exceptions import BusinessRuleError
from notifications import events

from .models import Shipment, ShipmentDirection, ShipmentEvent, ShipmentStatus


@transaction.atomic
def update_status(shipment, *, status, user, location="", description=""):
    """Append a tracking event, move the shipment status and notify the customer."""
    shipment = Shipment.objects.select_for_update().get(pk=shipment.pk, company=shipment.company)
    if shipment.is_closed:
        raise BusinessRuleError(f"{shipment} is {shipment.get_status_display().lower()} and cannot change.")
    event = ShipmentEvent.objects.create(
        shipment=shipment, status=status, location=location, description=description, created_by=user
    )
    shipment.status = status
    today = timezone.localdate()
    if status == ShipmentStatus.SHIPPED and not shipment.departed_on:
        shipment.departed_on = today
    if status == ShipmentStatus.DELIVERED and not shipment.arrived_on:
        shipment.arrived_on = today
    shipment.save(update_fields=["status", "departed_on", "arrived_on", "updated_at"])
    if shipment.direction == ShipmentDirection.EXPORT and shipment.notify_customer and shipment.sales_order_id:
        events.shipment_status_changed(shipment, event)
    return event


def shipment_initial_from_delivery(delivery):
    order = delivery.sales_order
    return {
        "direction": ShipmentDirection.EXPORT,
        "sales_order": order,
        "delivery": delivery,
        "port_of_loading": order.port_of_loading,
        "port_of_discharge": order.port_of_discharge,
        "container_number": delivery.vehicle_or_container,
    }
