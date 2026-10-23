import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.currency import BASE_CURRENCY, CURRENCY_CHOICES
from core.models import CompanyScopedModel
from core.numbering import next_number


class ShipmentDirection(models.TextChoices):
    EXPORT = "EXPORT", "Export / Outbound"
    IMPORT = "IMPORT", "Import / Inbound"


class ShipmentMode(models.TextChoices):
    SEA = "SEA", "Sea Freight"
    AIR = "AIR", "Air Freight"
    ROAD = "ROAD", "Road"
    COURIER = "COURIER", "Courier"


class ShipmentStatus(models.TextChoices):
    BOOKED = "BOOKED", "Booked"
    READY = "READY", "Ready for Dispatch"
    SHIPPED = "SHIPPED", "Shipped"
    IN_TRANSIT = "IN_TRANSIT", "In Transit"
    AT_PORT = "AT_PORT", "Arrived at Port"
    CUSTOMS = "CUSTOMS", "In Customs"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY", "Out for Delivery"
    DELIVERED = "DELIVERED", "Delivered"
    CANCELLED = "CANCELLED", "Cancelled"


class CustomsStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    FILED = "FILED", "GD Filed"
    CLEARED = "CLEARED", "Cleared"
    HELD = "HELD", "Held"


class Shipment(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    direction = models.CharField(max_length=6, choices=ShipmentDirection.choices, default=ShipmentDirection.EXPORT)
    sales_order = models.ForeignKey(
        "sales.SalesOrder", on_delete=models.PROTECT, null=True, blank=True, related_name="shipments"
    )
    delivery = models.ForeignKey(
        "sales.DeliveryNote", on_delete=models.PROTECT, null=True, blank=True, related_name="shipments"
    )
    purchase_order = models.ForeignKey(
        "purchasing.PurchaseOrder", on_delete=models.PROTECT, null=True, blank=True, related_name="shipments"
    )
    mode = models.CharField(max_length=8, choices=ShipmentMode.choices, default=ShipmentMode.SEA)
    carrier = models.CharField(max_length=100, blank=True, help_text="Shipping line / airline / courier")
    tracking_number = models.CharField(max_length=80, blank=True)
    container_number = models.CharField(max_length=40, blank=True)
    bl_number = models.CharField("B/L / AWB no.", max_length=60, blank=True)
    vessel_or_flight = models.CharField(max_length=80, blank=True)
    port_of_loading = models.CharField(max_length=80, blank=True)
    port_of_discharge = models.CharField(max_length=80, blank=True)
    etd = models.DateField("ETD", null=True, blank=True)
    eta = models.DateField("ETA", null=True, blank=True)
    departed_on = models.DateField(null=True, blank=True)
    arrived_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=ShipmentStatus.choices, default=ShipmentStatus.BOOKED)
    customs_status = models.CharField(max_length=8, choices=CustomsStatus.choices, default=CustomsStatus.PENDING)
    freight_cost = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    freight_currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    notify_customer = models.BooleanField(default=True, help_text="Send WhatsApp/email updates on status changes.")
    tracking_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_shipment_number")]
        indexes = [models.Index(fields=["company", "status"], name="idx_shipment_status")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("shipment_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "SHP", "SHP")
        super().save(*args, **kwargs)

    @property
    def public_url(self):
        return f"{settings.SITE_URL}{reverse('public_tracking', args=[self.tracking_token])}"

    @property
    def is_closed(self):
        return self.status in (ShipmentStatus.DELIVERED, ShipmentStatus.CANCELLED)

    @property
    def is_late(self):
        return not self.is_closed and self.eta is not None and self.eta < timezone.localdate()

    @property
    def party(self):
        if self.sales_order_id:
            return self.sales_order.customer
        if self.purchase_order_id:
            return self.purchase_order.supplier
        return None


class ShipmentEvent(models.Model):
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="events")
    timestamp = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=16, choices=ShipmentStatus.choices)
    location = models.CharField(max_length=120, blank=True)
    description = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-timestamp", "-id"]

    def __str__(self):
        return f"{self.shipment}: {self.get_status_display()}"
