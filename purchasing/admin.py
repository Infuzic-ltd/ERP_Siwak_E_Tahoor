from django.contrib import admin

from .models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine


class PurchaseOrderLineInline(admin.TabularInline):
    model = PurchaseOrderLine
    extra = 0


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "supplier", "order_date", "currency", "total", "status", "company")
    list_filter = ("company", "status")
    search_fields = ("number", "supplier__name")
    inlines = [PurchaseOrderLineInline]


@admin.register(GoodsReceipt)
class GoodsReceiptAdmin(admin.ModelAdmin):
    list_display = ("number", "supplier", "purchase_order", "date", "total", "payment_status", "company")
    list_filter = ("company", "payment_status")
