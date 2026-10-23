from django import forms
from django.forms import inlineformset_factory

from core.currency import BASE_CURRENCY
from core.documents import UniqueItemInlineFormSet
from core.forms import CompanyScopedModelForm, ErpForm
from inventory.models import Warehouse

from .models import SalesOrder, SalesOrderLine


class SalesOrderForm(CompanyScopedModelForm):
    class Meta:
        model = SalesOrder
        fields = [
            "customer",
            "order_date",
            "expected_delivery_date",
            "currency",
            "exchange_rate",
            "warehouse",
            "source",
            "customer_reference",
            "incoterm",
            "destination_country",
            "port_of_loading",
            "port_of_discharge",
            "notes",
        ]
        widgets = {"notes": forms.Textarea}

    def clean(self):
        cleaned = super().clean()
        rate = cleaned.get("exchange_rate")
        if cleaned.get("currency") == BASE_CURRENCY:
            cleaned["exchange_rate"] = 1
        elif rate is not None and rate <= 0:
            self.add_error("exchange_rate", "Rate must be greater than zero.")
        expected = cleaned.get("expected_delivery_date")
        if expected and cleaned.get("order_date") and expected < cleaned["order_date"]:
            self.add_error("expected_delivery_date", "Cannot be before the order date.")
        return cleaned


class SalesOrderLineForm(CompanyScopedModelForm):
    class Meta:
        model = SalesOrderLine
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


SalesOrderLineFormSet = inlineformset_factory(
    SalesOrder, SalesOrderLine, form=SalesOrderLineForm, formset=UniqueItemInlineFormSet, extra=1, can_delete=True
)


class DispatchForm(ErpForm):
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.all())
    date = forms.DateField()
    packages = forms.IntegerField(label="No. of cartons/packages", min_value=0, initial=0)
    gross_weight_kg = forms.DecimalField(max_digits=12, decimal_places=3, min_value=0, initial=0)
    net_weight_kg = forms.DecimalField(
        max_digits=12, decimal_places=3, min_value=0, initial=0, help_text="0 = calculate from item weights."
    )
    vehicle_or_container = forms.CharField(max_length=60, required=False)
    notes = forms.CharField(max_length=255, required=False)


class HoldForm(ErpForm):
    reason = forms.CharField(max_length=255)
