"""Tenant-aware building blocks shared by every module's views."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from .exceptions import BusinessRuleError


class CompanyRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.company is None:
            # Typical on a fresh database: a `createsuperuser` account has no company yet.
            if request.user.is_superuser:
                return redirect("company_setup")
            raise PermissionDenied(
                "Your account is not linked to a company yet. "
                "Ask your ERP administrator to add you under Settings → Users & Roles."
            )
        return super().dispatch(request, *args, **kwargs)


class ScopedPermissionMixin(CompanyRequiredMixin, PermissionRequiredMixin):
    """Login + company + (optional) Django permission check."""

    permission_required = None

    def has_permission(self):
        if self.permission_required is None:
            return True
        return super().has_permission()


class CompanyQuerysetMixin:
    def get_queryset(self):
        return super().get_queryset().filter(company=self.request.company)


class CompanyFormMixin:
    """Pass the company to the form and stamp company/created_by on new rows."""

    success_message = "Saved successfully."

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["company"] = self.request.company
        return kwargs

    def form_valid(self, form):
        if not form.instance.pk:
            form.instance.company = self.request.company
            form.instance.created_by = self.request.user
        try:
            response = super().form_valid(form)
        except BusinessRuleError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return response


class PageMetaMixin:
    title = ""
    back_url_name = None

    def get_title(self):
        return self.title

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = self.get_title()
        if self.back_url_name:
            context["back_url"] = reverse(self.back_url_name)
        return context


class ScopedListView(ScopedPermissionMixin, CompanyQuerysetMixin, PageMetaMixin, ListView):
    template_name = "core/generic_list.html"
    paginate_by = 25
    columns = ()
    search_fields = ()
    status_field = None
    select_related = ()
    create_url_name = None
    create_permission = None
    create_label = "New"

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.select_related:
            queryset = queryset.select_related(*self.select_related)
        query = self.request.GET.get("q", "").strip()
        if query and self.search_fields:
            condition = Q()
            for field in self.search_fields:
                condition |= Q(**{f"{field}__icontains": query})
            queryset = queryset.filter(condition)
        if self.status_field:
            status = self.request.GET.get(self.status_field)
            if status:
                queryset = queryset.filter(**{self.status_field: status})
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["columns"] = self.columns
        context["search_query"] = self.request.GET.get("q", "")
        context["searchable"] = bool(self.search_fields)
        if self.status_field:
            context["status_field"] = self.status_field
            context["status_choices"] = self.model._meta.get_field(self.status_field).choices
            context["current_status"] = self.request.GET.get(self.status_field, "")
        can_create = self.create_permission is None or self.request.user.has_perm(self.create_permission)
        if self.create_url_name and can_create:
            context["create_url"] = reverse(self.create_url_name)
            context["create_label"] = self.create_label
        return context


class ScopedCreateView(ScopedPermissionMixin, CompanyFormMixin, PageMetaMixin, CreateView):
    template_name = "core/generic_form.html"


class ScopedUpdateView(ScopedPermissionMixin, CompanyQuerysetMixin, CompanyFormMixin, PageMetaMixin, UpdateView):
    template_name = "core/generic_form.html"

    def get_title(self):
        return f"Edit {self.object}"


class ScopedDetailView(ScopedPermissionMixin, CompanyQuerysetMixin, DetailView):
    pass


class EditableRequiredMixin:
    """Block editing of documents that are no longer drafts (confirmed, posted ...)."""

    def _guard(self):
        obj = self.get_object()
        if not obj.is_editable:
            messages.error(self.request, f"{obj} can no longer be edited.")
            return redirect(obj.get_absolute_url())
        return None

    def get(self, request, *args, **kwargs):
        return self._guard() or super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        return self._guard() or super().post(request, *args, **kwargs)


class ActionView(ScopedPermissionMixin, View):
    """POST-only state transition (confirm, cancel, complete ...) on one document."""

    model = None
    http_method_names = ["post"]

    def get_object(self):
        return get_object_or_404(self.model, pk=self.kwargs["pk"], company=self.request.company)

    def perform(self, obj):
        raise NotImplementedError

    def post(self, request, pk):
        obj = self.get_object()
        try:
            message = self.perform(obj)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            if message:
                messages.success(request, message)
        return redirect(obj.get_absolute_url())
