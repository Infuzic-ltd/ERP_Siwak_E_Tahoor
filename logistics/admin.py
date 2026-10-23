from django.contrib import admin

from .models import Shipment, ShipmentEvent


class ShipmentEventInline(admin.TabularInline):
    model = ShipmentEvent
    extra = 0


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("number", "direction", "mode", "container_number", "eta", "status", "company")
    list_filter = ("company", "direction", "status", "customs_status")
    search_fields = ("number", "tracking_number", "container_number", "bl_number")
    inlines = [ShipmentEventInline]
