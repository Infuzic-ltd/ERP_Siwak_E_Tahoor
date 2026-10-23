import datetime
import math

from django.contrib import messages
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import FormView

from core.exceptions import BusinessRuleError
from core.mixins import (
    PageMetaMixin,
    ScopedCreateView,
    ScopedDetailView,
    ScopedListView,
    ScopedPermissionMixin,
    ScopedUpdateView,
)
from core.tables import Column

from . import services
from .forms import BatchForm, ItemForm, StockAdjustmentForm, StockTransferForm, WarehouseForm
from .models import Batch, Item, ItemCategory, MovementType, StockBalance, StockMovement, Warehouse

LABELS_PER_PAGE = 120
QTY_FIELD = DecimalField(max_digits=16, decimal_places=3)


class ItemListView(ScopedListView):
    model = Item
    permission_required = "inventory.view_item"
    title = "Items"
    template_name = "inventory/item_list.html"
    search_fields = ("sku", "name", "hs_code")
    status_field = "category"
    select_related = ("preferred_supplier",)
    create_url_name = "item_create"
    create_permission = "inventory.add_item"
    create_label = "New Item"
    columns = (
        Column("SKU", "sku", link=True),
        Column("Name", "name", link=True),
        Column("Category", "get_category_display"),
        Column("Unit", "get_unit_display"),
        Column("On Hand", "on_hand", "qty", align="end"),
        Column("Avg Cost", "avg_cost", "pkr", align="end"),
        Column("Reorder Level", "reorder_level", "qty", align="end"),
        Column("Batches", "track_batches", "bool"),
        Column("Active", "is_active", "bool"),
    )

    def get_queryset(self):
        return super().get_queryset().annotate(
            on_hand=Coalesce(Sum("balances__quantity"), Value(0), output_field=QTY_FIELD)
        )


class ItemCreateView(ScopedCreateView):
    model = Item
    form_class = ItemForm
    permission_required = "inventory.add_item"
    title = "New Item"
    back_url_name = "item_list"

    def get_initial(self):
        category = self.request.GET.get("category")
        return {"category": category} if category in ItemCategory.values else {}


class ItemUpdateView(ScopedUpdateView):
    model = Item
    form_class = ItemForm
    permission_required = "inventory.change_item"
    back_url_name = "item_list"


class ItemDetailView(ScopedDetailView):
    model = Item
    permission_required = "inventory.view_item"
    template_name = "inventory/item_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item = self.object
        balances = (
            StockBalance.objects.filter(company=self.request.company, item=item)
            .exclude(quantity=0)
            .select_related("warehouse", "batch")
            .order_by("warehouse__name", "batch__expiry_date")
        )
        context["balances"] = balances
        context["on_hand"] = sum((b.quantity for b in balances), 0)
        context["available"] = services.available_qty(self.request.company, item)
        context["stock_value"] = context["on_hand"] * item.avg_cost
        context["movements"] = item.movements.select_related("warehouse", "batch")[:50]
        context["used_in_boms"] = item.bom_usages.select_related("bom__product")
        context["active_bom"] = item.boms.filter(is_active=True).first()
        return context


class WarehouseListView(ScopedListView):
    model = Warehouse
    permission_required = "inventory.view_warehouse"
    title = "Warehouses"
    create_url_name = "warehouse_create"
    create_permission = "inventory.add_warehouse"
    create_label = "New Warehouse"
    columns = (
        Column("Code", "code", link=True),
        Column("Name", "name", link=True),
        Column("Address", "address"),
        Column("Default", "is_default", "bool"),
        Column("Active", "is_active", "bool"),
    )


class WarehouseCreateView(ScopedCreateView):
    model = Warehouse
    form_class = WarehouseForm
    permission_required = "inventory.add_warehouse"
    title = "New Warehouse"
    back_url_name = "warehouse_list"
    success_url = reverse_lazy("warehouse_list")


class WarehouseUpdateView(ScopedUpdateView):
    model = Warehouse
    form_class = WarehouseForm
    permission_required = "inventory.change_warehouse"
    back_url_name = "warehouse_list"
    success_url = reverse_lazy("warehouse_list")


class StockLevelView(ScopedPermissionMixin, View):
    """Warehouse-wise stock with valuation."""

    permission_required = "inventory.view_stockbalance"

    def get(self, request):
        company = request.company
        warehouses = Warehouse.objects.filter(company=company, is_active=True)
        warehouse = warehouses.filter(pk=request.GET.get("warehouse") or 0).first()
        category = request.GET.get("category", "")
        rows = StockBalance.objects.filter(company=company).exclude(quantity=0)
        if warehouse:
            rows = rows.filter(warehouse=warehouse)
        if category:
            rows = rows.filter(item__category=category)
        rows = (
            rows.values(
                "item_id", "item__sku", "item__name", "item__unit", "item__avg_cost", "warehouse__name"
            )
            .annotate(quantity=Sum("quantity"))
            .order_by("item__name", "warehouse__name")
        )
        total_value = 0
        for row in rows:
            row["value"] = row["quantity"] * row["item__avg_cost"]
            total_value += row["value"]
        return render(
            request,
            "inventory/stock_levels.html",
            {
                "title": "Stock Levels",
                "rows": rows,
                "warehouses": warehouses,
                "selected_warehouse": warehouse,
                "categories": ItemCategory.choices,
                "selected_category": category,
                "total_value": total_value,
            },
        )


class BatchListView(ScopedListView):
    model = Batch
    permission_required = "inventory.view_batch"
    title = "Batches & Expiry"
    template_name = "inventory/batch_list.html"
    search_fields = ("batch_no", "item__name", "item__sku")
    select_related = ("item",)

    def get_queryset(self):
        queryset = super().get_queryset().annotate(
            on_hand=Coalesce(Sum("balances__quantity"), Value(0), output_field=QTY_FIELD)
        )
        state = self.request.GET.get("state", "")
        today = timezone.localdate()
        if state == "in_stock":
            queryset = queryset.filter(on_hand__gt=0)
        elif state == "expired":
            queryset = queryset.filter(expiry_date__lte=today)
        elif state == "expiring":
            limit = today + datetime.timedelta(days=self.request.company.expiry_alert_days)
            queryset = queryset.filter(expiry_date__gt=today, expiry_date__lte=limit)
        elif state == "blocked":
            queryset = queryset.filter(is_blocked=True)
        return queryset.order_by("expiry_date", "batch_no")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["state"] = self.request.GET.get("state", "")
        context["alert_days"] = self.request.company.expiry_alert_days
        return context


class BatchDetailView(ScopedDetailView):
    model = Batch
    permission_required = "inventory.view_batch"
    template_name = "inventory/batch_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        batch = self.object
        context["status"] = batch.status_for(self.request.company.expiry_alert_days)
        context["balances"] = batch.balances.exclude(quantity=0).select_related("warehouse")
        context["movements"] = batch.movements.select_related("warehouse")[:100]
        # Traceability: which customers received this batch.
        context["deliveries"] = batch.delivery_lines.select_related(
            "delivery__sales_order__customer", "delivery"
        ).order_by("-delivery__date")
        return context


class BatchUpdateView(ScopedUpdateView):
    model = Batch
    form_class = BatchForm
    permission_required = "inventory.block_batch"


class BatchLabelsView(ScopedPermissionMixin, View):
    """Printable box labels: one per box, with batch, mfg and expiry dates."""

    permission_required = "inventory.view_batch"

    def get(self, request, pk):
        batch = get_object_or_404(Batch.objects.select_related("item"), pk=pk, company=request.company)
        produced = batch.production_orders.values_list("quantity", flat=True).first()
        on_hand = batch.balances.aggregate(total=Sum("quantity"))["total"] or 0
        default_total = int(produced or on_hand or 1)
        try:
            total = max(1, int(request.GET.get("count", default_total)))
            page = max(1, int(request.GET.get("page", 1)))
        except ValueError:
            total, page = default_total, 1
        pages = math.ceil(total / LABELS_PER_PAGE)
        page = min(page, pages)
        start = (page - 1) * LABELS_PER_PAGE + 1
        serials = range(start, min(start + LABELS_PER_PAGE, total + 1))
        return render(
            request,
            "inventory/batch_labels.html",
            {"batch": batch, "serials": serials, "total": total, "page": page, "pages": pages},
        )


class MovementListView(ScopedListView):
    model = StockMovement
    permission_required = "inventory.view_stockmovement"
    title = "Stock Movements"
    search_fields = ("reference", "item__name", "item__sku", "batch__batch_no", "note")
    status_field = "movement_type"
    select_related = ("item", "warehouse", "batch")
    paginate_by = 50
    columns = (
        Column("Date", "date", "date"),
        Column("Reference", "reference"),
        Column("Type", "get_movement_type_display"),
        Column("Item", "item.name"),
        Column("Warehouse", "warehouse.name"),
        Column("Batch", "batch.batch_no"),
        Column("Qty", "quantity", "qty", align="end"),
        Column("Unit Cost", "unit_cost", "pkr", align="end"),
        Column("Note", "note"),
    )


class StockAdjustmentView(ScopedPermissionMixin, PageMetaMixin, FormView):
    permission_required = "inventory.adjust_stock"
    form_class = StockAdjustmentForm
    template_name = "core/generic_form.html"
    title = "Stock Adjustment / Opening Stock"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["company"] = self.request.company
        return kwargs

    def get_initial(self):
        return {"item": self.request.GET.get("item"), "movement_type": MovementType.ADJUSTMENT}

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            reference = services.adjust_stock(
                company=self.request.company,
                item=data["item"],
                warehouse=data["warehouse"],
                quantity=data["quantity"],
                movement_type=data["movement_type"],
                unit_cost=data["unit_cost"],
                batch_no=data["batch_no"].strip(),
                mfg_date=data["mfg_date"],
                expiry_date=data["expiry_date"],
                note=data["note"],
                user=self.request.user,
            )
        except BusinessRuleError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        messages.success(self.request, f"Stock adjusted ({reference}).")
        return redirect("item_detail", pk=data["item"].pk)


class StockTransferView(ScopedPermissionMixin, PageMetaMixin, FormView):
    permission_required = "inventory.transfer_stock"
    form_class = StockTransferForm
    template_name = "core/generic_form.html"
    title = "Transfer Stock Between Warehouses"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["company"] = self.request.company
        return kwargs

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            reference = services.transfer_stock(
                company=self.request.company,
                item=data["item"],
                from_warehouse=data["from_warehouse"],
                to_warehouse=data["to_warehouse"],
                quantity=data["quantity"],
                batch=data["batch"],
                note=data["note"],
                user=self.request.user,
            )
        except BusinessRuleError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        messages.success(self.request, f"Stock transferred ({reference}).")
        return redirect("item_detail", pk=data["item"].pk)
