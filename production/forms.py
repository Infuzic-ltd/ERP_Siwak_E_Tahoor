from django import forms
from django.forms import inlineformset_factory

from core.documents import UniqueItemInlineFormSet
from core.forms import CompanyScopedModelForm
from inventory.models import ItemCategory

from .models import BillOfMaterials, BOMLine, ProductionOrder
from .services import active_bom


class BOMForm(CompanyScopedModelForm):
    class Meta:
        model = BillOfMaterials
        fields = ["product", "name", "output_quantity", "is_active", "notes"]
        widgets = {"notes": forms.Textarea}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = self.fields["product"].queryset.filter(category=ItemCategory.FINISHED)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("output_quantity") is not None and cleaned["output_quantity"] <= 0:
            self.add_error("output_quantity", "Must be greater than zero.")
        product = cleaned.get("product")
        if product and cleaned.get("is_active"):
            others = BillOfMaterials.objects.filter(company=self.company, product=product, is_active=True)
            if self.instance.pk:
                others = others.exclude(pk=self.instance.pk)
            if others.exists():
                self.add_error("is_active", f"{product.name} already has an active BOM. Deactivate it first.")
        return cleaned


class BOMLineForm(CompanyScopedModelForm):
    class Meta:
        model = BOMLine
        fields = ["component", "quantity"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["component"].queryset = self.fields["component"].queryset.exclude(
            category=ItemCategory.FINISHED
        )

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity is not None and quantity <= 0:
            raise forms.ValidationError("Must be greater than zero.")
        return quantity


class BOMLineFormSet(UniqueItemInlineFormSet):
    unique_field = "component"


BOMLineInlineFormSet = inlineformset_factory(
    BillOfMaterials, BOMLine, form=BOMLineForm, formset=BOMLineFormSet, extra=1, can_delete=True
)


class ProductionOrderForm(CompanyScopedModelForm):
    class Meta:
        model = ProductionOrder
        fields = ["product", "quantity", "warehouse", "planned_date", "notes"]
        widgets = {"notes": forms.Textarea}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = self.fields["product"].queryset.filter(
            category=ItemCategory.FINISHED, boms__is_active=True
        ).distinct()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("quantity") is not None and cleaned["quantity"] <= 0:
            self.add_error("quantity", "Must be greater than zero.")
        product = cleaned.get("product")
        if product:
            bom = active_bom(self.company, product)
            if bom is None:
                self.add_error("product", "This product has no active Bill of Materials.")
            else:
                self.instance.bom = bom
        return cleaned
