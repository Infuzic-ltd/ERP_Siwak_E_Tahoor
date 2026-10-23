from django.contrib import admin

from .models import Batch, Item, StockBalance, StockMovement, Warehouse


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "category", "unit", "avg_cost", "company", "is_active")
    list_filter = ("company", "category", "is_active")
    search_fields = ("sku", "name")


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "company", "is_default", "is_active")
    list_filter = ("company",)


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("batch_no", "item", "mfg_date", "expiry_date", "is_blocked", "company")
    list_filter = ("company", "is_blocked")
    search_fields = ("batch_no", "item__name")


@admin.register(StockBalance)
class StockBalanceAdmin(admin.ModelAdmin):
    list_display = ("item", "warehouse", "batch", "quantity", "company")
    list_filter = ("company", "warehouse")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # balances only change through stock movements


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("date", "reference", "movement_type", "item", "warehouse", "batch", "quantity", "company")
    list_filter = ("company", "movement_type")
    search_fields = ("reference", "item__name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
