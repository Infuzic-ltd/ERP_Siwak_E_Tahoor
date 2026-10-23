import datetime

from django import forms
from django.db.models import Q
from django.utils import timezone

from core.forms import CompanyScopedModelForm, ErpForm

from .models import Shipment, ShipmentDirection, ShipmentStatus

# Keep dropdowns short: only documents from the last year (plus the one already linked).
LOOKBACK_DAYS = 365


class ShipmentForm(CompanyScopedModelForm):
    class Meta:
        model = Shipment
        fields = [
            "direction",
            "sales_order",
            "delivery",
            "purchase_order",
            "mode",
            "carrier",
            "tracking_number",
            "container_number",
            "bl_number",
            "vessel_or_flight",
            "port_of_loading",
            "port_of_discharge",
            "etd",
            "eta",
            "customs_status",
            "freight_cost",
            "freight_currency",
            "notify_customer",
            "notes",
        ]
        widgets = {"notes": forms.Textarea}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        since = timezone.localdate() - datetime.timedelta(days=LOOKBACK_DAYS)
        for name, date_field in (("sales_order", "order_date"), ("delivery", "date"), ("purchase_order", "order_date")):
            current = getattr(self.instance, f"{name}_id", None) or self.initial.get(name)
            current_pk = getattr(current, "pk", current)
            condition = Q(**{f"{date_field}__gte": since})
            if current_pk:
                condition |= Q(pk=current_pk)
            self.fields[name].queryset = self.fields[name].queryset.filter(condition)

    def clean(self):
        cleaned = super().clean()
        direction = cleaned.get("direction")
        delivery, order = cleaned.get("delivery"), cleaned.get("sales_order")
        if delivery and not order:
            cleaned["sales_order"] = order = delivery.sales_order
        if delivery and order and delivery.sales_order_id != order.pk:
            self.add_error("delivery", "This delivery note belongs to a different sales order.")
        if direction == ShipmentDirection.EXPORT and not order:
            self.add_error("sales_order", "Export shipments must be linked to a sales order.")
        if direction == ShipmentDirection.IMPORT and not cleaned.get("purchase_order"):
            self.add_error("purchase_order", "Import shipments must be linked to a purchase order.")
        etd, eta = cleaned.get("etd"), cleaned.get("eta")
        if etd and eta and eta < etd:
            self.add_error("eta", "ETA cannot be before ETD.")
        return cleaned


class StatusUpdateForm(ErpForm):
    status = forms.ChoiceField(choices=ShipmentStatus.choices)
    location = forms.CharField(max_length=120, required=False)
    description = forms.CharField(max_length=255, required=False)
