from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.db.models import Q
from django.utils import timezone

from .currency import CURRENCY_CHOICES, FOREIGN_CURRENCIES
from .models import Company, ExchangeRate
from .roles import ROLE_NAMES


def scope_choice_fields(fields, company, instance=None):
    """Restrict every dropdown to the current company's (active) records.

    The record already selected on ``instance`` stays selectable even if it
    was deactivated later, so editing an old document never breaks.
    """
    for name, field in fields.items():
        if not isinstance(field, forms.ModelChoiceField):
            continue
        model = field.queryset.model
        model_fields = {f.name for f in model._meta.get_fields()}
        if "company" not in model_fields:
            continue
        queryset = field.queryset.filter(company=company)
        if "is_active" in model_fields:
            condition = Q(is_active=True)
            current_id = getattr(instance, f"{name}_id", None) if instance is not None else None
            if current_id:
                condition |= Q(pk=current_id)
            queryset = queryset.filter(condition)
        field.queryset = queryset


class BootstrapStyleMixin:
    def apply_bootstrap(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()
            if isinstance(widget, forms.DateInput) and not isinstance(widget, forms.DateTimeInput):
                widget.input_type = "date"
                widget.format = "%Y-%m-%d"
            if isinstance(widget, forms.Textarea) and str(widget.attrs.get("rows")) == "10":
                widget.attrs["rows"] = 2  # Django's default of 10 rows is far too tall for ERP forms
            if isinstance(field, forms.DecimalField):
                widget.attrs.setdefault("step", "any")


class ErpForm(BootstrapStyleMixin, forms.Form):
    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        scope_choice_fields(self.fields, company)
        self.apply_bootstrap()


class CompanyScopedModelForm(BootstrapStyleMixin, forms.ModelForm):
    # Fields that must be unique within the company (e.g. SKU, customer code).
    company_unique_fields = ()

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        scope_choice_fields(self.fields, company, self.instance)
        self.apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        model = self._meta.model
        for field_name in self.company_unique_fields:
            value = cleaned.get(field_name)
            if not value:
                continue
            duplicates = model.objects.filter(company=self.company, **{field_name: value})
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error(field_name, f"“{value}” is already used in this company.")
        return cleaned


class CompanySettingsForm(CompanyScopedModelForm):
    class Meta:
        model = Company
        # The WhatsApp number ID routes incoming orders between companies, so only the
        # platform superuser may set it (Django admin) — a tenant must not claim another's.
        exclude = ["is_active", "whatsapp_phone_number_id"]
        widgets = {"address": forms.Textarea, "bank_details": forms.Textarea, "invoice_terms": forms.Textarea}


def validate_positive_rate(rate):
    if rate is not None and rate <= 0:
        raise forms.ValidationError("Rate must be greater than zero.")
    return rate


class ExchangeRateForm(ErpForm):
    """Set the rate for a day. An existing rate for that day (auto or manual) is overwritten."""

    date = forms.DateField()
    currency = forms.ChoiceField(choices=[(code, label) for code, label in CURRENCY_CHOICES if code in FOREIGN_CURRENCIES])
    rate = forms.DecimalField(
        label="Rate (PKR per 1 unit)", max_digits=14, decimal_places=4, help_text="e.g. 278.45 for 1 USD"
    )

    def clean_rate(self):
        return validate_positive_rate(self.cleaned_data["rate"])

    def clean_date(self):
        date = self.cleaned_data["date"]
        # A future-dated rate would become the "latest" rate and silently apply to today's orders.
        if date > timezone.localdate():
            raise forms.ValidationError("Rates cannot be set for a future date.")
        return date


class ExchangeRateEditForm(CompanyScopedModelForm):
    class Meta:
        model = ExchangeRate
        fields = ["rate"]
        labels = {"rate": "Rate (PKR per 1 unit)"}

    def clean_rate(self):
        return validate_positive_rate(self.cleaned_data["rate"])


class NumberingSeriesForm(BootstrapStyleMixin, forms.Form):
    """Format and next number of one document series (e.g. invoices: INV-001)."""

    prefix = forms.RegexField(
        regex=r"^[A-Za-z0-9/_]{0,12}$", required=False, max_length=12,
        help_text="Letters, digits, / or _ (max 12). Example: INV",
        error_messages={"invalid": "Use only letters, digits, / or _ (no spaces)."},
    )
    separator = forms.ChoiceField(choices=[("-", "Dash  ( INV-001 )"), ("/", "Slash  ( INV/001 )"), ("", "None  ( INV001 )")],
                                  required=False)
    include_year = forms.BooleanField(required=False, label="Include year (restarts every year)")
    padding = forms.IntegerField(label="Digits", min_value=1, max_value=10, help_text="3 → 001, 4 → 0001")
    next_value = forms.IntegerField(label="Next number", min_value=1, max_value=99_999_999,
                                    help_text="The next document gets this number. Numbers already used are skipped automatically.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_bootstrap()

    def clean_prefix(self):
        return self.cleaned_data["prefix"].upper()


class CompanySetupForm(BootstrapStyleMixin, forms.Form):
    """First-run setup for a superuser who is not linked to any company."""

    CREATE, JOIN = "create", "join"
    action = forms.ChoiceField(
        choices=[(CREATE, "Create a new company"), (JOIN, "Join an existing company")], initial=CREATE
    )
    name = forms.CharField(label="New company name", max_length=150, required=False)
    company = forms.ModelChoiceField(
        label="Existing company", queryset=Company.objects.filter(is_active=True), required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.fields["company"].queryset.exists():
            self.fields["action"].choices = self.fields["action"].choices[:1]
            del self.fields["company"]
        self.apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("action") == self.CREATE and not (cleaned.get("name") or "").strip():
            self.add_error("name", "Enter the company name.")
        if cleaned.get("action") == self.JOIN and not cleaned.get("company"):
            self.add_error("company", "Choose a company.")
        return cleaned


class CompanyUserForm(ErpForm):
    """Create or edit a user that belongs to the current company."""

    username = forms.CharField(max_length=150)
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(required=False)
    phone = forms.CharField(max_length=20, required=False, help_text="WhatsApp number, e.g. 923001234567")
    role = forms.ModelChoiceField(queryset=Group.objects.none())
    is_active = forms.BooleanField(required=False, initial=True)
    password = forms.CharField(
        widget=forms.PasswordInput, required=False, help_text="Leave blank to keep the current password."
    )

    def __init__(self, *args, user_instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user_instance = user_instance
        self.fields["role"].queryset = Group.objects.filter(name__in=ROLE_NAMES).order_by("name")
        if user_instance is None:
            self.fields["password"].required = True
            self.fields["password"].help_text = ""

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        users = get_user_model().objects.filter(username__iexact=username)
        if self.user_instance:
            users = users.exclude(pk=self.user_instance.pk)
        if users.exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password, self.user_instance)
        return password
