from django import forms
from django.forms import inlineformset_factory

from core.currency import BASE_CURRENCY
from core.documents import UniqueItemInlineFormSet
from core.forms import CompanyScopedModelForm, ErpForm
from inventory.models import Warehouse

from .models import PurchaseOrder, PurchaseOrderLine


class PurchaseOrderForm(CompanyScopedModelForm):
    class Meta:
        model = PurchaseOrder
        fields = [
            "supplier",
            "order_date",
            "expected_date",
            "currency",
            "exchange_rate",
            "warehouse",
            "supplier_reference",
            "notes",
        ]
        widgets = {"notes": forms.Textarea}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("currency") == BASE_CURRENCY:
            cleaned["exchange_rate"] = 1
        elif cleaned.get("exchange_rate") is not None and cleaned["exchange_rate"] <= 0:
            self.add_error("exchange_rate", "Rate must be greater than zero.")
        expected = cleaned.get("expected_date")
        if expected and cleaned.get("order_date") and expected < cleaned["order_date"]:
            self.add_error("expected_date", "Cannot be before the order date.")
        return cleaned


class PurchaseOrderLineForm(CompanyScopedModelForm):
    class Meta:
        model = PurchaseOrderLine
        fields = ["item", "description", "quantity", "unit_price"]

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity is not None and quantity <= 0:
            raise forms.ValidationError("Must be greater than zero.")
        return quantity

    def clean_unit_price(self):
        price = self.cleaned_data["unit_price"]
        if price is not None and price < 0:
            raise forms.ValidationError("Cannot be negative.")
        return price


PurchaseOrderLineFormSet = inlineformset_factory(
    PurchaseOrder, PurchaseOrderLine, form=PurchaseOrderLineForm, formset=UniqueItemInlineFormSet,
    extra=1, can_delete=True,
)


class ReceiveForm(ErpForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.all())
    date = forms.DateField()
    supplier_invoice_no = forms.CharField(max_length=60, required=False)
    notes = forms.CharField(max_length=255, required=False)
