from django import forms

from core.forms import CompanyScopedModelForm

from .models import Customer, Supplier

PARTY_FIELDS = [
    "code",
    "name",
    "contact_person",
    "phone",
    "whatsapp",
    "email",
    "city",
    "country",
    "currency",
    "ntn",
    "payment_terms_days",
]


class CustomerForm(CompanyScopedModelForm):
    company_unique_fields = ("code",)

    class Meta:
        model = Customer
        fields = PARTY_FIELDS + ["credit_limit", "address", "notes", "is_active"]
        widgets = {"address": forms.Textarea, "notes": forms.Textarea}


class SupplierForm(CompanyScopedModelForm):
    company_unique_fields = ("code",)

    class Meta:
        model = Supplier
        fields = PARTY_FIELDS + ["lead_time_days", "is_international", "address", "notes", "is_active"]
        widgets = {"address": forms.Textarea, "notes": forms.Textarea}
