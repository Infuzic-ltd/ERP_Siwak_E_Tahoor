from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import FormView

from .currency import DISPLAY_CURRENCY_SESSION_KEY, FOREIGN_CURRENCIES, display_currency
from .exceptions import BusinessRuleError
from .forms import (
    CompanySettingsForm,
    CompanySetupForm,
    CompanyUserForm,
    ExchangeRateEditForm,
    ExchangeRateForm,
    NumberingSeriesForm,
)
from .mixins import PageMetaMixin, ScopedListView, ScopedPermissionMixin, ScopedUpdateView
from .models import Company, ExchangeRate, RateSource, UserProfile
from .numbering import DOCUMENT_TYPES, get_format, preview_next, save_series
from .rates import fetch_market_rates, latest_rate, latest_rates, set_manual_rate, store_rates
from .roles import ROLE_NAMES, make_company_admin
from .tables import Column


class CompanySetupView(LoginRequiredMixin, View):
    """Shown to a superuser with no company (e.g. after `createsuperuser` on a fresh database)."""

    template_name = "core/company_setup.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if not request.user.is_superuser:
                raise PermissionDenied("Only the system superuser can set up a company.")
            if request.company is not None:
                return redirect("dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, {"form": CompanySetupForm(), "title": "Set up your company"})

    def post(self, request):
        form = CompanySetupForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "title": "Set up your company"})
        with transaction.atomic():
            if form.cleaned_data["action"] == CompanySetupForm.CREATE:
                company = Company.objects.create(name=form.cleaned_data["name"].strip())
            else:
                company = form.cleaned_data["company"]
            make_company_admin(request.user, company)
        messages.success(request, f"You are now the administrator of {company}.")
        return redirect("dashboard")


class CompanySettingsView(ScopedPermissionMixin, View):
    permission_required = "core.manage_settings"
    template_name = "core/generic_form.html"

    def get(self, request):
        form = CompanySettingsForm(instance=request.company, company=request.company)
        return render(request, self.template_name, {"form": form, "title": "Company Settings"})

    def post(self, request):
        form = CompanySettingsForm(request.POST, request.FILES, instance=request.company, company=request.company)
        if form.is_valid():
            form.save()
            messages.success(request, "Company settings updated.")
            return redirect("company_settings")
        return render(request, self.template_name, {"form": form, "title": "Company Settings"})


class UserListView(ScopedPermissionMixin, View):
    permission_required = "core.manage_users"

    def get(self, request):
        profiles = (
            UserProfile.objects.filter(company=request.company)
            .select_related("user")
            .prefetch_related("user__groups")
            .order_by("user__username")
        )
        return render(request, "core/user_list.html", {"profiles": profiles, "title": "Users & Roles"})


class UserFormView(ScopedPermissionMixin, View):
    """Create or edit a user inside the current company (never across companies)."""

    permission_required = "core.manage_users"
    template_name = "core/generic_form.html"

    def get_user(self, pk):
        if pk is None:
            return None
        profile = get_object_or_404(UserProfile.objects.select_related("user"), user_id=pk, company=self.request.company)
        return profile.user

    def get(self, request, pk=None):
        user = self.get_user(pk)
        initial = {}
        if user:
            role = user.groups.filter(name__in=ROLE_NAMES).first()
            initial = {
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "phone": user.profile.phone,
                "role": role,
                "is_active": user.is_active,
            }
        form = CompanyUserForm(initial=initial, company=request.company, user_instance=user)
        return render(request, self.template_name, {"form": form, "title": f"Edit {user}" if user else "New User"})

    def post(self, request, pk=None):
        user = self.get_user(pk)
        form = CompanyUserForm(request.POST, company=request.company, user_instance=user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "title": "User"})
        data = form.cleaned_data
        if user == request.user and not data["is_active"]:
            form.add_error("is_active", "You cannot deactivate your own account.")
            return render(request, self.template_name, {"form": form, "title": "User"})
        with transaction.atomic():
            if user is None:
                user = get_user_model()(username=data["username"])
            user.username = data["username"]
            user.first_name = data["first_name"]
            user.last_name = data["last_name"]
            user.email = data["email"]
            user.is_active = data["is_active"]
            if data["password"]:
                user.set_password(data["password"])
            user.save()
            UserProfile.objects.update_or_create(
                user=user, defaults={"company": request.company, "phone": data["phone"]}
            )
            user.groups.remove(*Group.objects.filter(name__in=ROLE_NAMES))
            user.groups.add(data["role"])
        messages.success(request, f"User {user.username} saved.")
        return redirect("user_list")


class ExchangeRateListView(ScopedListView):
    model = ExchangeRate
    permission_required = "core.view_exchangerate"
    title = "Exchange Rates"
    template_name = "core/exchange_rate_list.html"
    create_url_name = "exchange_rate_create"
    create_permission = "core.add_exchangerate"
    create_label = "Set Rate"
    select_related = ("created_by",)
    columns = (
        Column("Date", "date", "date"),
        Column("Currency", "currency"),
        Column("Rate (PKR)", "rate", align="end"),
        Column("Source", "get_source_display"),
        Column("Last changed", "updated_at", "datetime"),
    )
    status_field = "currency"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["today"] = timezone.localdate()
        # Lets the quick form pre-fill the current rate of whichever currency is picked.
        context["latest_rate_map"] = {
            code: str(rate.rate) for code, rate in latest_rates(self.request.company).items()
        }
        context["quick_currency"] = self.request.GET.get("currency") or display_currency(self.request)
        return context


class ExchangeRateSetView(ScopedPermissionMixin, PageMetaMixin, FormView):
    """Define a rate yourself; it replaces any auto-fetched rate for that day."""

    permission_required = "core.add_exchangerate"
    form_class = ExchangeRateForm
    template_name = "core/generic_form.html"
    title = "Set Exchange Rate"
    back_url_name = "exchange_rate_list"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["company"] = self.request.company
        return kwargs

    def get_initial(self):
        currency = self.request.GET.get("currency") or display_currency(self.request)
        current = latest_rate(self.request.company, currency)
        return {"currency": currency, "date": timezone.localdate(), "rate": current.rate if current else None}

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            _, created = set_manual_rate(
                self.request.company, data["currency"], data["date"], data["rate"], self.request.user
            )
        except BusinessRuleError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        action = "set" if created else "updated"
        messages.success(
            self.request,
            f"{data['currency']} rate for {data['date']:%d %b %Y} {action} to {data['rate']} PKR. "
            "Already confirmed orders and invoices keep their locked rate.",
        )
        return redirect("exchange_rate_list")


class ExchangeRateUpdateView(ScopedUpdateView):
    model = ExchangeRate
    form_class = ExchangeRateEditForm
    permission_required = "core.change_exchangerate"
    success_url = reverse_lazy("exchange_rate_list")
    back_url_name = "exchange_rate_list"
    success_message = "Rate updated. Already confirmed orders and invoices keep their locked rate."

    def get_title(self):
        return f"Edit {self.object.currency} rate for {self.object.date:%d %b %Y}"

    def form_valid(self, form):
        # An edited rate is the user's own number; the daily auto-fetch must not overwrite it.
        form.instance.source = RateSource.MANUAL
        return super().form_valid(form)


class NumberingListView(ScopedPermissionMixin, View):
    """All document series with their format and the next number each will issue."""

    permission_required = "core.manage_settings"

    def get(self, request):
        series = []
        for key, doc in DOCUMENT_TYPES.items():
            next_value, example = preview_next(request.company, key)
            series.append({"key": key, "label": doc.label, "next_value": next_value, "example": example})
        return render(request, "core/numbering_list.html", {"title": "Document Numbering", "series": series})


class NumberingEditView(ScopedPermissionMixin, View):
    permission_required = "core.manage_settings"
    template_name = "core/numbering_form.html"

    def get_doc(self, key):
        if key not in DOCUMENT_TYPES:
            raise Http404
        return DOCUMENT_TYPES[key]

    def render_form(self, form, doc):
        return render(self.request, self.template_name, {"form": form, "doc": doc, "title": f"Numbering — {doc.label}"})

    def get(self, request, key):
        doc = self.get_doc(key)
        fmt = get_format(request.company, key)
        next_value, _ = preview_next(request.company, key)
        form = NumberingSeriesForm(initial={
            "prefix": fmt.prefix, "separator": fmt.separator, "include_year": fmt.include_year,
            "padding": fmt.padding, "next_value": next_value,
        })
        return self.render_form(form, doc)

    def post(self, request, key):
        doc = self.get_doc(key)
        form = NumberingSeriesForm(request.POST)
        if not form.is_valid():
            return self.render_form(form, doc)
        save_series(request.company, key, **form.cleaned_data)
        _, example = preview_next(request.company, key)
        messages.success(request, f"{doc.label} series saved. Next number: {example}")
        return redirect("numbering_list")


class SetDisplayCurrencyView(ScopedPermissionMixin, View):
    """Remember which second currency (besides PKR) this user wants to see figures in."""

    def post(self, request):
        code = request.POST.get("currency", "")
        if code in FOREIGN_CURRENCIES:
            request.session[DISPLAY_CURRENCY_SESSION_KEY] = code
        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
            next_url = reverse("dashboard")
        return redirect(next_url)


class FetchExchangeRatesView(ScopedPermissionMixin, View):
    permission_required = "core.add_exchangerate"

    def post(self, request):
        try:
            saved = store_rates(request.company, fetch_market_rates())
            messages.success(request, f"Fetched today's market rates ({saved} currencies updated).")
        except (BusinessRuleError, OSError, ValueError) as exc:
            messages.error(request, f"Could not fetch rates: {exc}")
        return redirect("exchange_rate_list")
