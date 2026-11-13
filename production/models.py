from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.models import CompanyScopedModel
from core.numbering import next_number


class BillOfMaterials(CompanyScopedModel):
    """Recipe of a finished product, e.g. 1 Miswak Box = 5 sticks + 5 wrappers + 1 box + 1 card."""

    product = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="boms")
    name = models.CharField(max_length=150)
    output_quantity = models.DecimalField(
        max_digits=14, decimal_places=3, default=1, help_text="Units of the product made from the quantities below."
    )
    is_active = models.BooleanField(default=True, help_text="Only one active BOM per product.")
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "bill of materials"
        verbose_name_plural = "bills of materials"
        ordering = ["product__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "product"], condition=Q(is_active=True), name="uniq_active_bom_per_product"
            )
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("bom_detail", args=[self.pk])

    @property
    def is_editable(self):
        return True


class BOMLine(models.Model):
    bom = models.ForeignKey(BillOfMaterials, on_delete=models.CASCADE, related_name="lines")
    component = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="bom_usages")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["bom", "component"], name="uniq_bom_component")]

    def __str__(self):
        return f"{self.component} × {self.quantity}"

    @property
    def quantity_per_unit(self):
        return self.quantity / self.bom.output_quantity


class ProductionStatus(models.TextChoices):
    DRAFT = "DRAFT", "Planned"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"


class ProductionOrder(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    product = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="production_orders")
    bom = models.ForeignKey(BillOfMaterials, on_delete=models.PROTECT, related_name="production_orders")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    warehouse = models.ForeignKey(
        "inventory.Warehouse", on_delete=models.PROTECT, related_name="+",
        help_text="Components are consumed from and finished goods put into this warehouse.",
    )
    planned_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=10, choices=ProductionStatus.choices, default=ProductionStatus.DRAFT)
    completed_date = models.DateField(null=True, blank=True)
    batch = models.ForeignKey(
        "inventory.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="production_orders"
    )
    total_cost = models.DecimalField(max_digits=18, decimal_places=2, default=0, help_text="PKR")
    sales_order = models.ForeignKey(
        "sales.SalesOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="production_orders"
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-planned_date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="uniq_production_number")]
        indexes = [models.Index(fields=["company", "status"], name="idx_production_status")]
        permissions = [("complete_productionorder", "Can complete or cancel production orders")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("production_order_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "PRD", on_date=self.planned_date)
        super().save(*args, **kwargs)

    @property
    def is_editable(self):
        return self.status == ProductionStatus.DRAFT

    @property
    def unit_cost(self):
        return self.total_cost / self.quantity if self.quantity else 0
