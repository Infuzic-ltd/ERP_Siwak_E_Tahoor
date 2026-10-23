from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from core.exceptions import BusinessRuleError
from core.mixins import ScopedCreateView, ScopedDetailView, ScopedListView, ScopedPermissionMixin, ScopedUpdateView
from core.tables import Column
from purchasing.models import PurchaseOrder
from sales.models import DeliveryNote

from . import services
from .forms import ShipmentForm, StatusUpdateForm
from .models import Shipment, ShipmentDirection


class ShipmentListView(ScopedListView):
    model = Shipment
    permission_required = "logistics.view_shipment"
    title = "Shipments & Tracking"
    search_fields = ("number", "tracking_number", "container_number", "bl_number", "carrier")
    status_field = "status"
    select_related = ("sales_order__customer", "purchase_order__supplier")
    create_url_name = "shipment_create"
    create_permission = "logistics.add_shipment"
    create_label = "New Shipment"
    columns = (
        Column("Shipment", "number", link=True),
        Column("Direction", "get_direction_display"),
        Column("Mode", "get_mode_display"),
        Column("Party", "party"),
        Column("Container", "container_number"),
        Column("B/L / AWB", "bl_number"),
        Column("ETA", "eta", "date"),
        Column("Customs", "get_customs_status_display", "badge"),
        Column("Status", "get_status_display", "badge"),
    )


class ShipmentCreateView(ScopedCreateView):
    model = Shipment
    form_class = ShipmentForm
    permission_required = "logistics.add_shipment"
    title = "New Shipment"
    back_url_name = "shipment_list"

    def get_initial(self):
        company = self.request.company
        delivery_id = self.request.GET.get("delivery")
        po_id = self.request.GET.get("purchase_order")
        if delivery_id:
            delivery = get_object_or_404(DeliveryNote, pk=delivery_id, company=company)
            return services.shipment_initial_from_delivery(delivery)
        if po_id:
            order = get_object_or_404(PurchaseOrder, pk=po_id, company=company)
            return {"direction": ShipmentDirection.IMPORT, "purchase_order": order, "notify_customer": False}
        return {}


class ShipmentUpdateView(ScopedUpdateView):
    model = Shipment
    form_class = ShipmentForm
    permission_required = "logistics.change_shipment"
    back_url_name = "shipment_list"


class ShipmentDetailView(ScopedDetailView):
    model = Shipment
    permission_required = "logistics.view_shipment"
    template_name = "logistics/shipment_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "sales_order__customer", "purchase_order__supplier", "delivery"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["events"] = self.object.events.select_related("created_by")
        context["status_form"] = StatusUpdateForm(
            company=self.request.company, initial={"status": self.object.status}
        )
        return context


class ShipmentStatusView(ScopedPermissionMixin, View):
    permission_required = "logistics.change_shipment"

    def post(self, request, pk):
        shipment = get_object_or_404(Shipment, pk=pk, company=request.company)
        form = StatusUpdateForm(request.POST, company=request.company)
        if not form.is_valid():
            messages.error(request, "Choose a valid status.")
            return redirect(shipment.get_absolute_url())
        try:
            services.update_status(shipment, user=request.user, **form.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Tracking updated.")
        return redirect(shipment.get_absolute_url())


class PublicTrackingView(View):
    """Customer-facing tracking page. Shows status only — no prices or internal data."""

    def get(self, request, token):
        shipment = get_object_or_404(
            Shipment.objects.select_related("sales_order"), tracking_token=token
        )
        company = shipment.company
        return render(
            request,
            "logistics/public_tracking.html",
            {"shipment": shipment, "events": shipment.events.all(), "company": company},
        )
