from django.contrib import admin

from .models import DeliveryNote, SalesInvoice, SalesOrder, SalesOrderLine


class SalesOrderLineInline(admin.TabularInline):
    model = SalesOrderLine
    extra = 0


@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "customer", "order_date", "currency", "total", "status", "company")
    list_filter = ("company", "status", "source")
    search_fields = ("number", "customer__name")
    inlines = [SalesOrderLineInline]


@admin.register(DeliveryNote)
class DeliveryNoteAdmin(admin.ModelAdmin):
    list_display = ("number", "sales_order", "date", "warehouse", "company")
    list_filter = ("company",)


@admin.register(SalesInvoice)
class SalesInvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "customer", "date", "currency", "total", "payment_status", "company")
    list_filter = ("company", "payment_status")
    search_fields = ("number", "customer__name")
