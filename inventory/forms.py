from django import forms

from core.forms import CompanyScopedModelForm, ErpForm

from .models import Batch, Item, MovementType, Warehouse


class ItemForm(CompanyScopedModelForm):
    company_unique_fields = ("sku",)

    class Meta:
        model = Item
        fields = [
            "sku",
            "name",
            "category",
            "unit",
            "hs_code",
            "standard_cost",
            "sale_price_pkr",
            "sale_price_usd",
            "reorder_level",
            "reorder_qty",
            "preferred_supplier",
            "net_weight_kg",
            "shelf_life_months",
            "track_batches",
            "is_active",
            "image",
            "description",
        ]
        widgets = {"description": forms.Textarea}


class WarehouseForm(CompanyScopedModelForm):
    company_unique_fields = ("code",)

    class Meta:
        model = Warehouse
        fields = ["code", "name", "address", "is_default", "is_active"]


class BatchForm(CompanyScopedModelForm):
    class Meta:
        model = Batch
        fields = ["mfg_date", "expiry_date", "is_blocked", "block_reason", "notes"]

    def clean(self):
        cleaned = super().clean()
        mfg, expiry = cleaned.get("mfg_date"), cleaned.get("expiry_date")
        if mfg and expiry and expiry <= mfg:
            self.add_error("expiry_date", "Expiry date must be after the manufacturing date.")
        return cleaned


class StockAdjustmentForm(ErpForm):
    item = forms.ModelChoiceField(queryset=Item.objects.all())
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.all())
    movement_type = forms.ChoiceField(
        label="Type",
        choices=[(MovementType.OPENING, "Opening Stock"), (MovementType.ADJUSTMENT, "Adjustment (+/-)")],
    )
    quantity = forms.DecimalField(
        max_digits=14, decimal_places=3, help_text="Positive adds stock, negative removes (write-off)."
    )
    unit_cost = forms.DecimalField(
        label="Unit cost (PKR)", max_digits=18, decimal_places=4, required=False,
        help_text="For stock added. Defaults to the item's current cost.",
    )
    batch_no = forms.CharField(
        max_length=40, required=False, help_text="Batch-tracked items: leave blank to auto-number (when adding)."
    )
    mfg_date = forms.DateField(label="Manufacturing date", required=False)
    expiry_date = forms.DateField(required=False, help_text="Blank = manufacturing date + shelf life.")
    note = forms.CharField(max_length=255)

    def clean(self):
        cleaned = super().clean()
        quantity = cleaned.get("quantity")
        if quantity is not None and quantity == 0:
            self.add_error("quantity", "Quantity cannot be zero.")
        if quantity is not None and quantity < 0 and cleaned.get("movement_type") == MovementType.OPENING:
            self.add_error("quantity", "Opening stock must be positive.")
        if cleaned.get("unit_cost") is not None and cleaned["unit_cost"] < 0:
            self.add_error("unit_cost", "Cost cannot be negative.")
        return cleaned


class StockTransferForm(ErpForm):
    item = forms.ModelChoiceField(queryset=Item.objects.all())
    from_warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.all())
    to_warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.all())
    quantity = forms.DecimalField(max_digits=14, decimal_places=3, min_value=0.001)
    batch = forms.ModelChoiceField(
        queryset=Batch.objects.all(), required=False, help_text="Leave blank to move earliest-expiry stock first."
    )
    note = forms.CharField(max_length=255, required=False)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("from_warehouse") and cleaned.get("from_warehouse") == cleaned.get("to_warehouse"):
            self.add_error("to_warehouse", "Choose a different warehouse.")
        batch, item = cleaned.get("batch"), cleaned.get("item")
        if batch and item and batch.item_id != item.pk:
            self.add_error("batch", "This batch belongs to a different item.")
        return cleaned
