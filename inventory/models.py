import datetime

from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.models import Company, CompanyScopedModel
from core.validators import validate_image_size


class ItemCategory(models.TextChoices):
    RAW = "RAW", "Raw Material"
    PACKAGING = "PACKAGING", "Packaging Material"
    FINISHED = "FINISHED", "Finished Goods"


class Unit(models.TextChoices):
    PCS = "PCS", "Pcs"
    STICK = "STICK", "Sticks"
    BOX = "BOX", "Boxes"
    CARTON = "CTN", "Cartons"
    KG = "KG", "Kg"
    GRAM = "G", "Grams"
    LITRE = "L", "Litres"
    METER = "M", "Meters"
    ROLL = "ROLL", "Rolls"
    DOZEN = "DOZ", "Dozens"


class Warehouse(CompanyScopedModel):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=255, blank=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_default", "name"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_warehouse_code")]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("warehouse_edit", args=[self.pk])


class Item(CompanyScopedModel):
    sku = models.CharField("SKU", max_length=40)
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=10, choices=ItemCategory.choices)
    unit = models.CharField(max_length=6, choices=Unit.choices, default=Unit.PCS)
    description = models.TextField(blank=True)
    image = models.ImageField(
        upload_to="items/", blank=True, validators=[validate_image_size],
        help_text="Product photo (PNG/JPG, max 2 MB). A placeholder is shown until one is uploaded.",
    )
    hs_code = models.CharField("HS code", max_length=20, blank=True, help_text="Customs tariff code for exports.")
    standard_cost = models.DecimalField(
        max_digits=18, decimal_places=4, default=0, help_text="Expected purchase/production cost per unit (PKR)."
    )
    avg_cost = models.DecimalField(
        max_digits=18, decimal_places=4, default=0, editable=False, help_text="Weighted average cost (PKR)."
    )
    sale_price_pkr = models.DecimalField("Sale price (PKR)", max_digits=18, decimal_places=2, default=0)
    sale_price_usd = models.DecimalField("Export price (USD)", max_digits=18, decimal_places=2, default=0)
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    reorder_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    track_batches = models.BooleanField(
        default=False, help_text="Track batch number, manufacturing and expiry date for this item."
    )
    shelf_life_months = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Leave blank to use the company default (6 months)."
    )
    net_weight_kg = models.DecimalField(max_digits=10, decimal_places=3, default=0, help_text="Per unit, for packing lists.")
    preferred_supplier = models.ForeignKey(
        "partners.Supplier", on_delete=models.SET_NULL, null=True, blank=True, related_name="preferred_items"
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category", "name"]
        constraints = [models.UniqueConstraint(fields=["company", "sku"], name="uniq_item_sku")]
        indexes = [models.Index(fields=["company", "category"], name="idx_item_category")]

    def __str__(self):
        return f"{self.name} ({self.sku})"

    def get_absolute_url(self):
        return reverse("item_detail", args=[self.pk])

    @property
    def unit_cost(self):
        """Cost used for valuation/shortage amounts before any stock has been received."""
        return self.avg_cost or self.standard_cost


class Batch(CompanyScopedModel):
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="batches")
    batch_no = models.CharField(max_length=40)
    mfg_date = models.DateField("Manufacturing date")
    expiry_date = models.DateField(null=True, blank=True)
    is_blocked = models.BooleanField(default=False)
    block_reason = models.CharField(max_length=150, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["expiry_date", "batch_no"]
        verbose_name_plural = "batches"
        constraints = [models.UniqueConstraint(fields=["company", "item", "batch_no"], name="uniq_batch_no")]
        indexes = [models.Index(fields=["company", "expiry_date"], name="idx_batch_expiry")]
        permissions = [("block_batch", "Can block/unblock batches")]

    def __str__(self):
        return self.batch_no

    def get_absolute_url(self):
        return reverse("batch_detail", args=[self.pk])

    @property
    def is_expired(self):
        # A batch is unusable ON its expiry date, so it can never ship on the last day.
        return bool(self.expiry_date and self.expiry_date <= timezone.localdate())

    @property
    def is_usable(self):
        return not self.is_blocked and not self.is_expired

    @property
    def days_to_expiry(self):
        if not self.expiry_date:
            return None
        return (self.expiry_date - timezone.localdate()).days

    def status_for(self, alert_days):
        if self.is_blocked:
            return "BLOCKED", "Blocked"
        if self.is_expired:
            return "EXPIRED", "Expired"
        if self.days_to_expiry is not None and self.days_to_expiry <= alert_days:
            return "PENDING", f"Expiring in {self.days_to_expiry} days"
        return "ACTIVE", "Active"


class StockBalance(models.Model):
    """Current quantity per item / warehouse / batch, kept in sync by inventory.services."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="balances")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="balances")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="balances")
    quantity = models.DecimalField(max_digits=16, decimal_places=3, default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # Separate constraints because NULL batches are never equal in a plain UNIQUE index.
            models.UniqueConstraint(
                fields=["company", "item", "warehouse", "batch"],
                condition=Q(batch__isnull=False),
                name="uniq_balance_with_batch",
            ),
            models.UniqueConstraint(
                fields=["company", "item", "warehouse"],
                condition=Q(batch__isnull=True),
                name="uniq_balance_without_batch",
            ),
        ]
        indexes = [models.Index(fields=["company", "item"], name="idx_balance_item")]

    def __str__(self):
        return f"{self.item} @ {self.warehouse}: {self.quantity}"


class MovementType(models.TextChoices):
    OPENING = "OPENING", "Opening Stock"
    RECEIPT = "RECEIPT", "Purchase Receipt"
    ADJUSTMENT = "ADJUSTMENT", "Adjustment"
    TRANSFER_IN = "TRANSFER_IN", "Transfer In"
    TRANSFER_OUT = "TRANSFER_OUT", "Transfer Out"
    PRODUCTION_IN = "PRODUCTION_IN", "Production Output"
    PRODUCTION_OUT = "PRODUCTION_OUT", "Production Consumption"
    SALES_DISPATCH = "SALES_DISPATCH", "Sales Dispatch"


class StockMovement(CompanyScopedModel):
    """Immutable stock ledger. Positive quantity = stock in, negative = stock out."""

    date = models.DateField(default=datetime.date.today)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="movements")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="movements")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    quantity = models.DecimalField(max_digits=16, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=4, default=0, help_text="PKR")
    reference = models.CharField(max_length=50, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["company", "item", "date"], name="idx_movement_item_date"),
            models.Index(fields=["company", "date"], name="idx_movement_date"),
            models.Index(fields=["company", "reference"], name="idx_movement_ref"),
        ]
        permissions = [("adjust_stock", "Can post stock adjustments"), ("transfer_stock", "Can transfer stock")]

    def __str__(self):
        return f"{self.reference} {self.item} {self.quantity}"

    @property
    def value(self):
        return self.quantity * self.unit_cost
