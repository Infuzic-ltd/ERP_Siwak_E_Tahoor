from django.contrib import admin

from .models import CashAccount, Expense, LedgerEntry, Payment


@admin.register(CashAccount)
class CashAccountAdmin(admin.ModelAdmin):
    list_display = ("name", "account_type", "currency", "company", "is_active")
    list_filter = ("company",)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("number", "direction", "date", "customer", "supplier", "amount", "currency", "company")
    list_filter = ("company", "direction")
    search_fields = ("number",)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("number", "date", "category", "amount", "currency", "company")
    list_filter = ("company", "category")


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    list_display = ("date", "reference", "entry_type", "customer", "supplier", "debit", "credit", "currency", "company")
    list_filter = ("company", "entry_type")
