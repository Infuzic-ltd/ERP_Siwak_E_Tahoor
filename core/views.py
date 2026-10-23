from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View

from .exceptions import BusinessRuleError
from .forms import CompanySettingsForm, CompanyUserForm, ExchangeRateForm
from .mixins import ScopedCreateView, ScopedListView, ScopedPermissionMixin
from .models import ExchangeRate, UserProfile
from .rates import fetch_market_rates, store_rates
from .roles import ROLE_NAMES
from .tables import Column


class CompanySettingsView(ScopedPermissionMixin, View):
    permission_required = "core.manage_settings"
    template_name = "core/generic_form.html"

    def get(self, request):
        form = CompanySettingsForm(instance=request.company, company=request.company)
        return render(request, self.template_name, {"form": form, "title": "Company Settings"})

    def post(self, request):
        form = CompanySettingsForm(request.POST, instance=request.company, company=request.company)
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
    create_label = "Add Rate"
    columns = (
        Column("Date", "date", "date"),
        Column("Currency", "currency"),
        Column("Rate (PKR)", "rate", align="end"),
        Column("Source", "get_source_display"),
    )
    status_field = "currency"


class ExchangeRateCreateView(ScopedCreateView):
    model = ExchangeRate
    form_class = ExchangeRateForm
    permission_required = "core.add_exchangerate"
    title = "Add Exchange Rate"
    success_url = reverse_lazy("exchange_rate_list")
    back_url_name = "exchange_rate_list"


class FetchExchangeRatesView(ScopedPermissionMixin, View):
    permission_required = "core.add_exchangerate"

    def post(self, request):
        try:
            saved = store_rates(request.company, fetch_market_rates())
            messages.success(request, f"Fetched today's market rates ({saved} currencies updated).")
        except (BusinessRuleError, OSError, ValueError) as exc:
            messages.error(request, f"Could not fetch rates: {exc}")
        return redirect("exchange_rate_list")
