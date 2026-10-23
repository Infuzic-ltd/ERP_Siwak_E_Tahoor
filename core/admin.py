from django.contrib import admin

from .models import Company, DocumentSequence, ExchangeRate, UserProfile


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "country", "is_active")
    search_fields = ("name",)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "company", "phone")
    list_filter = ("company",)
    search_fields = ("user__username",)


@admin.register(ExchangeRate)
class ExchangeRateAdmin(admin.ModelAdmin):
    list_display = ("date", "currency", "rate", "source", "company")
    list_filter = ("company", "currency", "source")


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(admin.ModelAdmin):
    list_display = ("company", "key", "year", "last_value")
    list_filter = ("company",)
