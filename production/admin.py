from django.contrib import admin

from .models import BillOfMaterials, BOMLine, ProductionOrder


class BOMLineInline(admin.TabularInline):
    model = BOMLine
    extra = 0


@admin.register(BillOfMaterials)
class BillOfMaterialsAdmin(admin.ModelAdmin):
    list_display = ("name", "product", "output_quantity", "is_active", "company")
    list_filter = ("company", "is_active")
    inlines = [BOMLineInline]


@admin.register(ProductionOrder)
class ProductionOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "product", "quantity", "status", "planned_date", "batch", "company")
    list_filter = ("company", "status")
    search_fields = ("number",)
