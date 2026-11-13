from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from core.currency import BASE_CURRENCY
from core.documents import DocumentFormView, item_price_map
from core.exceptions import BusinessRuleError
from core.rates import latest_rates
from core.mixins import ActionView, ScopedDetailView, ScopedListView, ScopedPermissionMixin
from core.rates import get_rate
from core.tables import Column
from inventory.models import Item
from inventory.services import available_by_item

from . import services
from .forms import DispatchForm, HoldForm, SalesOrderForm, SalesOrderLineFormSet
from .models import DeliveryNote, SalesInvoice, SalesOrder, SalesOrderStatus


class SalesOrderListView(ScopedListView):
    model = SalesOrder
    permission_required = "sales.view_salesorder"
    title = "Sales Orders"
    search_fields = ("number", "customer__name", "customer_reference", "destination_country")
    status_field = "status"
    select_related = ("customer",)
    create_url_name = "sales_order_create"
    create_permission = "sales.add_salesorder"
    create_label = "New Sales Order"
    columns = (
        Column("Order No.", "number", link=True),
        Column("Date", "order_date", "date"),
        Column("Customer", "customer.name"),
        Column("Source", "get_source_display"),
        Column("Destination", "destination_country"),
        Column("Total", "total", "money", align="end"),
        Column("Status", "get_status_display", "badge"),
    )


class SalesOrderFormView(DocumentFormView):
    model = SalesOrder
    form_class = SalesOrderForm
    formset_class = SalesOrderLineFormSet
    permission_required = "sales.add_salesorder"
    title = "New Sales Order"
    lines_title = "Order Lines"

    def get_initial(self):
        # Initial values override instance data in ModelForms, so only pre-fill on create.
        customer = self.request.GET.get("customer")
        return {"customer": customer} if customer and "pk" not in self.kwargs else {}

    def get_extra_context(self):
        items = Item.objects.filter(company=self.request.company, is_active=True)
        rates = {code: str(rate.rate) for code, rate in latest_rates(self.request.company).items()}
        return {"item_prices": item_price_map(items), "price_mode": "sale", "currency_rates": rates}

    def after_save(self, order):
        # The rate is deliberately left blank on drafts: confirmation locks the rate of the order
        # date as it stands then, so a rate the user corrects in the meantime is the one used.
        services.recalculate_total(order)


class SalesOrderUpdateView(SalesOrderFormView):
    permission_required = "sales.change_salesorder"


class SalesOrderDetailView(ScopedDetailView):
    model = SalesOrder
    permission_required = "sales.view_salesorder"
    template_name = "sales/order_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("customer", "warehouse")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        order = self.object
        context["lines"] = order.lines.select_related("item")
        if order.exchange_rate is None:
            try:
                context["rate_preview"] = get_rate(order.company, order.currency, order.order_date)
            except BusinessRuleError:
                context["rate_preview"] = None
        if order.status not in (SalesOrderStatus.DELIVERED, SalesOrderStatus.CANCELLED):
            context["analysis"] = services.requirement_analysis(order)
        context["deliveries"] = order.deliveries.select_related("warehouse", "invoice")
        context["invoices"] = order.invoices.all()
        context["production_orders"] = order.production_orders.select_related("product")
        context["purchase_orders"] = order.purchase_orders.select_related("supplier")
        context["shipments"] = order.shipments.all()
        context["hold_form"] = HoldForm(company=self.request.company)
        return context


class ConfirmOrderView(ActionView):
    model = SalesOrder
    permission_required = "sales.confirm_salesorder"

    def perform(self, order):
        order, production_orders = services.confirm_order(order, self.request.user)
        message = f"{order.number} confirmed at 1 {order.currency} = {order.exchange_rate} PKR."
        if order.status == SalesOrderStatus.ON_HOLD:
            messages.warning(self.request, f"{order.number} placed ON HOLD: {order.hold_reason}")
        if production_orders:
            message += f" {len(production_orders)} production order(s) created for the shortfall."
        return message


class HoldOrderView(ActionView):
    model = SalesOrder
    permission_required = "sales.confirm_salesorder"

    def perform(self, order):
        form = HoldForm(self.request.POST, company=self.request.company)
        if not form.is_valid():
            raise BusinessRuleError("Enter a reason for the hold.")
        services.hold_order(order, form.cleaned_data["reason"])
        return f"{order.number} is on hold."


class ReleaseOrderView(ActionView):
    model = SalesOrder
    permission_required = "sales.confirm_salesorder"

    def perform(self, order):
        services.release_hold(order)
        return f"{order.number} released."


class CancelOrderView(ActionView):
    model = SalesOrder
    permission_required = "sales.confirm_salesorder"

    def perform(self, order):
        services.cancel_order(order)
        return f"{order.number} cancelled."


class CreateShortagePOView(ActionView):
    model = SalesOrder
    permission_required = "purchasing.add_purchaseorder"

    def perform(self, order):
        orders, unassigned = services.create_purchase_orders_for_shortage(order, self.request.user)
        if unassigned:
            names = ", ".join(item.name for item in unassigned)
            messages.warning(self.request, f"No preferred supplier set for: {names}. Create those POs manually.")
        if not orders:
            return ""
        return "Draft purchase order(s) created: " + ", ".join(po.number for po in orders)


class DispatchOrderView(ScopedPermissionMixin, View):
    permission_required = "sales.dispatch_salesorder"
    template_name = "sales/dispatch_form.html"

    def get_order(self, pk):
        order = get_object_or_404(SalesOrder.objects.select_related("customer"), pk=pk, company=self.request.company)
        if not order.can_dispatch:
            raise BusinessRuleError(f"{order} is {order.get_status_display().lower()} and cannot be dispatched.")
        return order

    def render_form(self, order, form, entered=None):
        lines = list(order.lines.select_related("item"))
        warehouse = form["warehouse"].value()
        stock = available_by_item(
            self.request.company, [line.item_id for line in lines], warehouse=warehouse or None
        )
        rows = [
            {
                "line": line,
                "available": stock.get(line.item_id, 0),
                "value": (entered or {}).get(line.pk, line.remaining_qty if line.remaining_qty > 0 else 0),
            }
            for line in lines
        ]
        return render(self.request, self.template_name, {"order": order, "form": form, "rows": rows, "title": f"Dispatch {order}"})

    def get(self, request, pk):
        try:
            order = self.get_order(pk)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
            return redirect("sales_order_detail", pk=pk)
        form = DispatchForm(
            company=request.company, initial={"warehouse": order.warehouse_id, "date": timezone.localdate()}
        )
        return self.render_form(order, form)

    def post(self, request, pk):
        try:
            order = self.get_order(pk)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
            return redirect("sales_order_detail", pk=pk)
        form = DispatchForm(request.POST, company=request.company)
        quantities = {}
        for line in order.lines.all():
            raw = request.POST.get(f"qty_{line.pk}", "").strip() or "0"
            try:
                quantities[line.pk] = Decimal(raw)
            except InvalidOperation:
                form.add_error(None, f"Invalid quantity for {line.item}.")
        if form.is_valid():
            data = form.cleaned_data
            try:
                delivery = services.dispatch_order(
                    order,
                    warehouse=data["warehouse"],
                    quantities=quantities,
                    user=request.user,
                    date=data["date"],
                    packages=data["packages"],
                    gross_weight_kg=data["gross_weight_kg"],
                    net_weight_kg=data["net_weight_kg"],
                    vehicle_or_container=data["vehicle_or_container"],
                    notes=data["notes"],
                )
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Dispatched as {delivery.number}; invoice {delivery.invoice.number} created.")
                return redirect("delivery_detail", pk=delivery.pk)
        return self.render_form(order, form, quantities)


class SalesOrderPrintView(ScopedDetailView):
    """Proforma invoice."""

    model = SalesOrder
    permission_required = "sales.view_salesorder"
    template_name = "sales/order_print.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lines"] = self.object.lines.select_related("item")
        return context


class DeliveryDetailView(ScopedDetailView):
    """Delivery note / packing list (printable) with batch numbers."""

    model = DeliveryNote
    permission_required = "sales.view_deliverynote"
    template_name = "sales/delivery_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("sales_order__customer", "warehouse")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lines"] = self.object.lines.select_related("item", "batch")
        context["invoice"] = getattr(self.object, "invoice", None)
        return context


class InvoiceListView(ScopedListView):
    model = SalesInvoice
    permission_required = "sales.view_salesinvoice"
    title = "Sales Invoices"
    search_fields = ("number", "customer__name", "sales_order__number")
    status_field = "payment_status"
    select_related = ("customer", "sales_order")
    columns = (
        Column("Invoice No.", "number", link=True),
        Column("Date", "date", "date"),
        Column("Customer", "customer.name"),
        Column("Order", "sales_order.number"),
        Column("Due", "due_date", "date"),
        Column("Total", "total", "money", align="end"),
        Column("Total (PKR)", "total_pkr", "pkr", align="end"),
        Column("Outstanding", "outstanding", "money", align="end"),
        Column("Status", "get_payment_status_display", "badge"),
    )


class InvoiceDetailView(ScopedDetailView):
    """Commercial invoice with batch no., mfg and expiry dates (printable)."""

    model = SalesInvoice
    permission_required = "sales.view_salesinvoice"
    template_name = "sales/invoice_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("customer", "sales_order", "delivery")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lines"] = self.object.lines.select_related("item", "batch")
        context["payments"] = self.object.payments.all()
        context["today_rate"] = None
        if self.object.currency != BASE_CURRENCY:
            try:
                context["today_rate"] = get_rate(self.request.company, self.object.currency)
            except BusinessRuleError:
                pass
        return context
