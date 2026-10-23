import datetime

from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.currency import BASE_CURRENCY, CURRENCY_CHOICES
from core.models import CompanyScopedModel
from core.numbering import next_number
from finance.models import PayableDocumentMixin


class PurchaseOrderStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    ORDERED = "ORDERED", "Ordered"
    PARTIAL = "PARTIAL", "Partially Received"
    RECEIVED = "RECEIVED", "Received"
    CANCELLED = "CANCELLED", "Cancelled"


class PurchaseOrder(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    supplier = models.ForeignKey("partners.Supplier", on_delete=models.PROTECT, related_name="purchase_orders")
    order_date = models.DateField(default=datetime.date.today)
    expected_date = models.DateField(null=True, blank=True, help_text="Blank = order date + supplier lead time.")
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True,
        help_text="PKR per unit. Leave blank to use the order-date rate; locked when the PO is sent.",
    )
    status = models.CharField(max_length=10, choices=PurchaseOrderStatus.choices, default=PurchaseOrderStatus.DRAFT)
    warehouse = models.ForeignKey(
        "inventory.Warehouse", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="Default receiving warehouse.",
    )
    supplier_reference = models.CharField(max_length=60, blank=True)
    sales_order = models.ForeignKey(
        "sales.SalesOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="purchase_orders"
    )
    notes = models.TextField(blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0, editable=False)

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_po_number")]
        indexes = [
            models.Index(fields=["company", "status"], name="idx_po_status"),
            models.Index(fields=["company", "order_date"], name="idx_po_date"),
        ]
        permissions = [
            ("approve_purchaseorder", "Can send and cancel purchase orders"),
            ("receive_purchaseorder", "Can receive goods against purchase orders"),
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("purchase_order_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "PO", "PO", on_date=self.order_date)
        super().save(*args, **kwargs)

    @property
    def is_editable(self):
        return self.status == PurchaseOrderStatus.DRAFT

    @property
    def can_receive(self):
        return self.status in (PurchaseOrderStatus.ORDERED, PurchaseOrderStatus.PARTIAL)

    @property
    def is_overdue(self):
        """Lead-time alert: goods expected but not (fully) received."""
        return self.can_receive and self.expected_date is not None and self.expected_date < timezone.localdate()


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=4)
    received_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0, editable=False)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.item} × {self.quantity}"

    @property
    def line_total(self):
        return (self.quantity or 0) * (self.unit_price or 0)

    @property
    def remaining_qty(self):
        return self.quantity - self.received_qty


class GoodsReceipt(PayableDocumentMixin, CompanyScopedModel):
    """GRN: goods received against a PO. Also acts as the supplier bill (payable)."""

    number = models.CharField(max_length=30, blank=True)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    supplier = models.ForeignKey("partners.Supplier", on_delete=models.PROTECT, related_name="receipts")
    date = models.DateField(default=datetime.date.today)
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    supplier_invoice_no = models.CharField(max_length=60, blank=True)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(max_digits=14, decimal_places=4, default=1)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    total_pkr = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    due_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_grn_number")]
        indexes = [models.Index(fields=["company", "date"], name="idx_grn_date")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("goods_receipt_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "GRN", "GRN", on_date=self.date)
        super().save(*args, **kwargs)


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines")
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey("inventory.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=4)
    unit_cost_pkr = models.DecimalField(max_digits=18, decimal_places=4)

    class Meta:
        ordering = ["id"]

    @property
    def line_total(self):
        return self.quantity * self.unit_price
