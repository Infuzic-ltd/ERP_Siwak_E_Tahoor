from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from core.documents import DocumentFormView, item_price_map
from core.exceptions import BusinessRuleError
from core.rates import latest_rates
from core.mixins import ActionView, ScopedDetailView, ScopedListView, ScopedPermissionMixin
from core.tables import Column
from core.utils import parse_date
from inventory.models import Item

from . import services
from .forms import PurchaseOrderForm, PurchaseOrderLineFormSet, ReceiveForm
from .models import GoodsReceipt, PurchaseOrder


class PurchaseOrderListView(ScopedListView):
    model = PurchaseOrder
    permission_required = "purchasing.view_purchaseorder"
    title = "Purchase Orders"
    template_name = "purchasing/order_list.html"
    search_fields = ("number", "supplier__name", "supplier_reference")
    status_field = "status"
    select_related = ("supplier",)
    create_url_name = "purchase_order_create"
    create_permission = "purchasing.add_purchaseorder"
    create_label = "New Purchase Order"
    columns = (
        Column("PO No.", "number", link=True),
        Column("Date", "order_date", "date"),
        Column("Supplier", "supplier.name"),
        Column("Expected", "expected_date", "date"),
        Column("Total", "total", "money", align="end"),
        Column("Status", "get_status_display", "badge"),
    )


class PurchaseOrderFormView(DocumentFormView):
    model = PurchaseOrder
    form_class = PurchaseOrderForm
    formset_class = PurchaseOrderLineFormSet
    permission_required = "purchasing.add_purchaseorder"
    title = "New Purchase Order"
    lines_title = "Order Lines"

    def get_initial(self):
        supplier = self.request.GET.get("supplier")
        return {"supplier": supplier} if supplier and "pk" not in self.kwargs else {}

    def get_extra_context(self):
        items = Item.objects.filter(company=self.request.company, is_active=True)
        rates = {code: str(rate.rate) for code, rate in latest_rates(self.request.company).items()}
        return {"item_prices": item_price_map(items), "price_mode": "cost", "currency_rates": rates}

    def after_save(self, order):
        services.recalculate_total(order)


class PurchaseOrderUpdateView(PurchaseOrderFormView):
    permission_required = "purchasing.change_purchaseorder"


class PurchaseOrderDetailView(ScopedDetailView):
    model = PurchaseOrder
    permission_required = "purchasing.view_purchaseorder"
    template_name = "purchasing/order_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("supplier", "warehouse", "sales_order")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lines"] = self.object.lines.select_related("item")
        context["receipts"] = self.object.receipts.select_related("warehouse")
        context["shipments"] = self.object.shipments.all()
        return context


class PurchaseOrderPrintView(PurchaseOrderDetailView):
    template_name = "purchasing/order_print.html"


class SendOrderView(ActionView):
    model = PurchaseOrder
    permission_required = "purchasing.approve_purchaseorder"

    def perform(self, order):
        order = services.send_order(order, self.request.user)
        return f"{order.number} sent to supplier. Rate locked at {order.exchange_rate} PKR/{order.currency}."


class CancelPurchaseOrderView(ActionView):
    model = PurchaseOrder
    permission_required = "purchasing.approve_purchaseorder"

    def perform(self, order):
        services.cancel_order(order)
        return f"{order.number} cancelled."


class ReceiveGoodsView(ScopedPermissionMixin, View):
    permission_required = "purchasing.receive_purchaseorder"
    template_name = "purchasing/receive_form.html"

    def get_order(self, pk):
        return get_object_or_404(PurchaseOrder.objects.select_related("supplier"), pk=pk, company=self.request.company)

    def render_form(self, order, form, entered=None):
        rows = []
        for line in order.lines.select_related("item"):
            values = (entered or {}).get(line.pk, {})
            rows.append(
                {
                    "line": line,
                    "quantity": values.get("quantity", line.remaining_qty if line.remaining_qty > 0 else 0),
                    "batch_no": values.get("batch_no", ""),
                    "mfg_date": values.get("mfg_date") or "",
                    "expiry_date": values.get("expiry_date") or "",
                }
            )
        return render(self.request, self.template_name, {"order": order, "form": form, "rows": rows, "title": f"Receive {order}"})

    def get(self, request, pk):
        order = self.get_order(pk)
        if not order.can_receive:
            messages.error(request, f"{order} is {order.get_status_display().lower()}; send it before receiving.")
            return redirect(order.get_absolute_url())
        form = ReceiveForm(company=request.company, initial={"warehouse": order.warehouse_id, "date": timezone.localdate()})
        return self.render_form(order, form)

    def post(self, request, pk):
        order = self.get_order(pk)
        form = ReceiveForm(request.POST, company=request.company)
        entered = {}
        for line in order.lines.all():
            raw = request.POST.get(f"qty_{line.pk}", "").strip() or "0"
            try:
                quantity = Decimal(raw)
            except InvalidOperation:
                form.add_error(None, f"Invalid quantity for {line.item}.")
                quantity = Decimal("0")
            entered[line.pk] = {
                "line_id": line.pk,
                "quantity": quantity,
                "batch_no": request.POST.get(f"batch_{line.pk}", ""),
                "mfg_date": parse_date(request.POST.get(f"mfg_{line.pk}")),
                "expiry_date": parse_date(request.POST.get(f"exp_{line.pk}")),
            }
        if form.is_valid():
            data = form.cleaned_data
            try:
                receipt = services.receive_goods(
                    order,
                    warehouse=data["warehouse"],
                    lines=list(entered.values()),
                    user=request.user,
                    date=data["date"],
                    supplier_invoice_no=data["supplier_invoice_no"],
                    notes=data["notes"],
                )
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Goods received: {receipt.number}.")
                return redirect(receipt.get_absolute_url())
        return self.render_form(order, form, entered)


class GoodsReceiptListView(ScopedListView):
    model = GoodsReceipt
    permission_required = "purchasing.view_goodsreceipt"
    title = "Goods Receipts (GRN) / Supplier Bills"
    search_fields = ("number", "supplier__name", "purchase_order__number", "supplier_invoice_no")
    status_field = "payment_status"
    select_related = ("supplier", "purchase_order", "warehouse")
    columns = (
        Column("GRN No.", "number", link=True),
        Column("Date", "date", "date"),
        Column("Supplier", "supplier.name"),
        Column("PO", "purchase_order.number"),
        Column("Supplier Inv.", "supplier_invoice_no"),
        Column("Total", "total", "money", align="end"),
        Column("Outstanding", "outstanding", "money", align="end"),
        Column("Payment", "get_payment_status_display", "badge"),
    )


class GoodsReceiptDetailView(ScopedDetailView):
    model = GoodsReceipt
    permission_required = "purchasing.view_goodsreceipt"
    template_name = "purchasing/receipt_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("supplier", "purchase_order", "warehouse")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lines"] = self.object.lines.select_related("item", "batch")
        context["payments"] = self.object.payments.all()
        return context


class ReorderView(ScopedPermissionMixin, View):
    """Low-stock items with suggested quantities; one click creates draft POs."""

    permission_required = "purchasing.view_purchaseorder"

    def get(self, request):
        return render(
            request,
            "purchasing/reorder.html",
            {"title": "Reorder Suggestions", "suggestions": services.reorder_suggestions(request.company)},
        )

    def post(self, request):
        if not request.user.has_perm("purchasing.add_purchaseorder"):
            messages.error(request, "You are not allowed to create purchase orders.")
            return redirect("reorder")
        selected = {int(pk) for pk in request.POST.getlist("item") if pk.isdigit()}
        needs = [
            (row["item"], row["suggested"])
            for row in services.reorder_suggestions(request.company)
            if row["item"].pk in selected and row["suggested"] > 0
        ]
        if not needs:
            messages.error(request, "Select at least one item with a suggested quantity.")
            return redirect("reorder")
        orders, unassigned = services.create_draft_purchase_orders(
            company=request.company, user=request.user, needs=needs, note="Reorder (low stock)"
        )
        if unassigned:
            messages.warning(request, "No preferred supplier for: " + ", ".join(i.name for i in unassigned))
        if orders:
            messages.success(request, "Draft PO(s) created: " + ", ".join(po.number for po in orders))
        return redirect("purchase_order_list")
