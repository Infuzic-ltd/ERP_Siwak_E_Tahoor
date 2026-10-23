from core.mixins import ScopedCreateView, ScopedDetailView, ScopedListView, ScopedUpdateView
from core.tables import Column
from finance.services import party_balances

from .forms import CustomerForm, SupplierForm
from .models import Customer, Supplier

HISTORY_LIMIT = 15

PARTY_COLUMNS = (
    Column("Code", "code", link=True),
    Column("Name", "name", link=True),
    Column("Contact", "contact_person"),
    Column("Phone", "phone"),
    Column("City", "city"),
    Column("Country", "country"),
    Column("Currency", "currency"),
    Column("Active", "is_active", "bool"),
)


class CustomerListView(ScopedListView):
    model = Customer
    permission_required = "partners.view_customer"
    title = "Customers"
    columns = PARTY_COLUMNS
    search_fields = ("code", "name", "phone", "city", "country")
    create_url_name = "customer_create"
    create_permission = "partners.add_customer"
    create_label = "New Customer"


class CustomerCreateView(ScopedCreateView):
    model = Customer
    form_class = CustomerForm
    permission_required = "partners.add_customer"
    title = "New Customer"
    back_url_name = "customer_list"


class CustomerUpdateView(ScopedUpdateView):
    model = Customer
    form_class = CustomerForm
    permission_required = "partners.change_customer"
    back_url_name = "customer_list"


class CustomerDetailView(ScopedDetailView):
    """Complete customer record: orders, invoices, payments and balance."""

    model = Customer
    permission_required = "partners.view_customer"
    template_name = "partners/customer_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customer = self.object
        context["orders"] = customer.sales_orders.order_by("-order_date", "-id")[:HISTORY_LIMIT]
        context["invoices"] = customer.invoices.order_by("-date", "-id")[:HISTORY_LIMIT]
        context["payments"] = customer.payments.select_related("account").order_by("-date", "-id")[:HISTORY_LIMIT]
        context["balances"] = party_balances(customer)
        context["export_countries"] = (
            customer.sales_orders.exclude(destination_country="")
            .values_list("destination_country", flat=True)
            .distinct()
        )
        return context


class SupplierListView(ScopedListView):
    model = Supplier
    permission_required = "partners.view_supplier"
    title = "Suppliers"
    columns = PARTY_COLUMNS + (Column("Lead Time (days)", "lead_time_days", align="end"),)
    search_fields = ("code", "name", "phone", "city", "country")
    create_url_name = "supplier_create"
    create_permission = "partners.add_supplier"
    create_label = "New Supplier"


class SupplierCreateView(ScopedCreateView):
    model = Supplier
    form_class = SupplierForm
    permission_required = "partners.add_supplier"
    title = "New Supplier"
    back_url_name = "supplier_list"


class SupplierUpdateView(ScopedUpdateView):
    model = Supplier
    form_class = SupplierForm
    permission_required = "partners.change_supplier"
    back_url_name = "supplier_list"


class SupplierDetailView(ScopedDetailView):
    """Complete supplier record: POs, deliveries (GRNs), payments and balance."""

    model = Supplier
    permission_required = "partners.view_supplier"
    template_name = "partners/supplier_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        supplier = self.object
        context["orders"] = supplier.purchase_orders.order_by("-order_date", "-id")[:HISTORY_LIMIT]
        context["receipts"] = supplier.receipts.select_related("purchase_order").order_by("-date", "-id")[:HISTORY_LIMIT]
        context["payments"] = supplier.payments.select_related("account").order_by("-date", "-id")[:HISTORY_LIMIT]
        context["balances"] = party_balances(supplier)
        context["supplied_items"] = supplier.preferred_items.filter(is_active=True)
        return context
