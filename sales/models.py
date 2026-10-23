import datetime
from decimal import Decimal

from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.currency import BASE_CURRENCY, CURRENCY_CHOICES, to_base
from core.models import CompanyScopedModel
from core.numbering import next_number
from finance.models import PayableDocumentMixin, PaymentStatus


class SalesOrderStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    CONFIRMED = "CONFIRMED", "Confirmed"
    ON_HOLD = "ON_HOLD", "On Hold"
    PARTIAL = "PARTIAL", "Partially Dispatched"
    DELIVERED = "DELIVERED", "Dispatched"
    CANCELLED = "CANCELLED", "Cancelled"


class OrderSource(models.TextChoices):
    MANUAL = "MANUAL", "Manual"
    WHATSAPP = "WHATSAPP", "WhatsApp Catalog"
    EMAIL = "EMAIL", "Email"
    PHONE = "PHONE", "Phone"


class Incoterm(models.TextChoices):
    EXW = "EXW", "EXW - Ex Works"
    FOB = "FOB", "FOB - Free on Board"
    CFR = "CFR", "CFR - Cost & Freight"
    CIF = "CIF", "CIF - Cost, Insurance & Freight"
    DAP = "DAP", "DAP - Delivered at Place"
    DDP = "DDP", "DDP - Delivered Duty Paid"


class SalesOrder(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    customer = models.ForeignKey("partners.Customer", on_delete=models.PROTECT, related_name="sales_orders")
    order_date = models.DateField(default=datetime.date.today)
    expected_delivery_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True,
        help_text="PKR per unit. Leave blank to use the rate of the order date; locked on confirmation.",
    )
    status = models.CharField(max_length=10, choices=SalesOrderStatus.choices, default=SalesOrderStatus.DRAFT)
    source = models.CharField(max_length=10, choices=OrderSource.choices, default=OrderSource.MANUAL)
    external_id = models.CharField(
        max_length=120, blank=True, editable=False, help_text="WhatsApp message id; prevents duplicate orders."
    )
    warehouse = models.ForeignKey(
        "inventory.Warehouse", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="Default dispatch warehouse.",
    )
    customer_reference = models.CharField("Customer PO / ref", max_length=60, blank=True)
    destination_country = models.CharField(max_length=80, blank=True)
    port_of_loading = models.CharField(max_length=80, blank=True)
    port_of_discharge = models.CharField(max_length=80, blank=True)
    incoterm = models.CharField(max_length=3, choices=Incoterm.choices, blank=True)
    hold_reason = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0, editable=False)
    confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_sales_order_number")]
        indexes = [
            models.Index(fields=["company", "status"], name="idx_so_status"),
            models.Index(fields=["company", "order_date"], name="idx_so_date"),
            models.Index(fields=["company", "external_id"], name="idx_so_external_id"),
        ]
        permissions = [
            ("confirm_salesorder", "Can confirm, hold and cancel sales orders"),
            ("dispatch_salesorder", "Can dispatch sales orders"),
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("sales_order_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "SO", "SO", on_date=self.order_date)
        super().save(*args, **kwargs)

    @property
    def is_editable(self):
        return self.status == SalesOrderStatus.DRAFT

    @property
    def can_dispatch(self):
        return self.status in (SalesOrderStatus.CONFIRMED, SalesOrderStatus.PARTIAL)

    @property
    def total_pkr(self):
        return to_base(self.total, self.exchange_rate) if self.exchange_rate else None

    @property
    def total_quantity(self):
        return sum((line.quantity for line in self.lines.all()), Decimal("0"))


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=4)
    delivered_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0, editable=False)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.item} × {self.quantity}"

    @property
    def line_total(self):
        return (self.quantity or 0) * (self.unit_price or 0)

    @property
    def remaining_qty(self):
        return self.quantity - self.delivered_qty


class DeliveryNote(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="deliveries")
    date = models.DateField(default=datetime.date.today)
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    packages = models.PositiveIntegerField("No. of cartons/packages", default=0)
    gross_weight_kg = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    net_weight_kg = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    vehicle_or_container = models.CharField(max_length=60, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_delivery_number")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("delivery_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "DN", "DN", on_date=self.date)
        super().save(*args, **kwargs)


class DeliveryLine(models.Model):
    delivery = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name="delivery_lines")
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "inventory.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="delivery_lines"
    )
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=4, default=0, help_text="PKR cost (COGS)")

    class Meta:
        ordering = ["id"]


class SalesInvoice(PayableDocumentMixin, CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    customer = models.ForeignKey("partners.Customer", on_delete=models.PROTECT, related_name="invoices")
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="invoices")
    delivery = models.OneToOneField(DeliveryNote, on_delete=models.PROTECT, related_name="invoice")
    date = models.DateField(default=datetime.date.today)
    due_date = models.DateField()
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(max_digits=14, decimal_places=4, default=1)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    total_pkr = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    cost_pkr = models.DecimalField("COGS (PKR)", max_digits=18, decimal_places=2, default=0)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_invoice_number")]
        indexes = [
            models.Index(fields=["company", "date"], name="idx_invoice_date"),
            models.Index(fields=["company", "payment_status"], name="idx_invoice_status"),
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("invoice_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "INV", "INV", on_date=self.date)
        super().save(*args, **kwargs)

    @property
    def is_overdue(self):
        return self.payment_status != PaymentStatus.PAID and self.due_date < timezone.localdate()

    @property
    def profit_pkr(self):
        return self.total_pkr - self.cost_pkr


class SalesInvoiceLine(models.Model):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="invoice_lines")
    description = models.CharField(max_length=255, blank=True)
    batch = models.ForeignKey("inventory.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=4)
    line_total = models.DecimalField(max_digits=18, decimal_places=2)
    line_total_pkr = models.DecimalField(max_digits=18, decimal_places=2)
    cost_pkr = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
