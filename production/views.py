from core.documents import DocumentFormView, item_price_map
from core.mixins import (
    ActionView,
    EditableRequiredMixin,
    ScopedCreateView,
    ScopedDetailView,
    ScopedListView,
    ScopedUpdateView,
)
from core.tables import Column
from inventory.models import Item, Warehouse
from inventory.services import available_by_item

from . import services
from .forms import BOMForm, BOMLineInlineFormSet, ProductionOrderForm
from .models import BillOfMaterials, ProductionOrder


class BOMListView(ScopedListView):
    model = BillOfMaterials
    permission_required = "production.view_billofmaterials"
    title = "Bills of Materials"
    search_fields = ("name", "product__name", "product__sku")
    select_related = ("product",)
    create_url_name = "bom_create"
    create_permission = "production.add_billofmaterials"
    create_label = "New BOM"
    columns = (
        Column("Name", "name", link=True),
        Column("Product", "product.name"),
        Column("Output Qty", "output_quantity", "qty", align="end"),
        Column("Active", "is_active", "bool"),
    )


class BOMCreateView(DocumentFormView):
    model = BillOfMaterials
    form_class = BOMForm
    formset_class = BOMLineInlineFormSet
    permission_required = "production.add_billofmaterials"
    title = "New Bill of Materials"
    lines_title = "Components"

    def get_extra_context(self):
        items = Item.objects.filter(company=self.request.company, is_active=True)
        return {"item_prices": item_price_map(items)}


class BOMUpdateView(BOMCreateView):
    permission_required = "production.change_billofmaterials"


class BOMDetailView(ScopedDetailView):
    model = BillOfMaterials
    permission_required = "production.view_billofmaterials"
    template_name = "production/bom_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["capacity"] = services.production_capacity(self.request.company, self.object)
        return context


class ProductionOrderListView(ScopedListView):
    model = ProductionOrder
    permission_required = "production.view_productionorder"
    title = "Production Orders"
    search_fields = ("number", "product__name", "batch__batch_no")
    status_field = "status"
    select_related = ("product", "warehouse", "batch", "sales_order")
    create_url_name = "production_order_create"
    create_permission = "production.add_productionorder"
    create_label = "New Production Order"
    columns = (
        Column("Number", "number", link=True),
        Column("Planned", "planned_date", "date"),
        Column("Product", "product.name"),
        Column("Qty", "quantity", "qty", align="end"),
        Column("Warehouse", "warehouse.name"),
        Column("Batch", "batch.batch_no"),
        Column("Sales Order", "sales_order.number"),
        Column("Status", "get_status_display", "badge"),
    )


class ProductionOrderCreateView(ScopedCreateView):
    model = ProductionOrder
    form_class = ProductionOrderForm
    permission_required = "production.add_productionorder"
    title = "New Production Order"
    back_url_name = "production_order_list"

    def get_initial(self):
        default_warehouse = Warehouse.objects.filter(company=self.request.company, is_active=True).first()
        return {"product": self.request.GET.get("product"), "warehouse": default_warehouse}


class ProductionOrderUpdateView(EditableRequiredMixin, ScopedUpdateView):
    model = ProductionOrder
    form_class = ProductionOrderForm
    permission_required = "production.change_productionorder"
    back_url_name = "production_order_list"


class ProductionOrderDetailView(ScopedDetailView):
    model = ProductionOrder
    permission_required = "production.view_productionorder"
    template_name = "production/production_order_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("product", "bom", "warehouse", "batch", "sales_order")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        order = self.object
        requirements = services.component_requirements(order.bom, order.quantity)
        available = available_by_item(
            self.request.company, [component.pk for component, _ in requirements], order.warehouse
        )
        rows = []
        for component, required in requirements:
            stock = available.get(component.pk, 0)
            rows.append(
                {
                    "component": component,
                    "required": required,
                    "available": stock,
                    "shortage": max(required - stock, 0),
                    "cost": required * component.unit_cost,
                }
            )
        context["requirements"] = rows
        context["has_shortage"] = any(row["shortage"] > 0 for row in rows)
        context["estimated_cost"] = sum(row["cost"] for row in rows)
        return context


class CompleteProductionView(ActionView):
    model = ProductionOrder
    permission_required = "production.complete_productionorder"

    def perform(self, order):
        order = services.complete_production(order, self.request.user)
        batch_text = f" Batch {order.batch} created." if order.batch else ""
        return f"{order.number} completed.{batch_text}"


class CancelProductionView(ActionView):
    model = ProductionOrder
    permission_required = "production.complete_productionorder"

    def perform(self, order):
        services.cancel_production(order)
        return f"{order.number} cancelled."
