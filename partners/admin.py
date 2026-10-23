from django.contrib import admin

from .models import Customer, Supplier


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "city", "country", "currency", "company", "is_active")
    list_filter = ("company", "is_active", "currency")
    search_fields = ("code", "name", "phone")


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "city", "country", "lead_time_days", "company", "is_active")
    list_filter = ("company", "is_active", "is_international")
    search_fields = ("code", "name", "phone")
