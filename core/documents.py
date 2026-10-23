"""Header + lines editing (BOM, sales order, purchase order) in one reusable view."""
from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from .exceptions import BusinessRuleError
from .mixins import ScopedPermissionMixin


class UniqueItemInlineFormSet(forms.BaseInlineFormSet):
    """Inline formset that rejects the same item on two lines."""

    unique_field = "item"

    def clean(self):
        super().clean()
        seen = set()
        active_lines = 0
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or form.cleaned_data.get("DELETE"):
                continue
            value = form.cleaned_data.get(self.unique_field)
            if value is None:
                continue
            active_lines += 1
            if value.pk in seen:
                raise forms.ValidationError(f"{value} appears on more than one line. Combine them into one line.")
            seen.add(value.pk)
        if active_lines == 0:
            raise forms.ValidationError("Add at least one line.")


class DocumentFormView(ScopedPermissionMixin, View):
    model = None
    form_class = None
    formset_class = None
    template_name = "core/document_form.html"
    title = ""
    lines_title = "Lines"

    def get_object(self):
        pk = self.kwargs.get("pk")
        if pk is None:
            return None
        return get_object_or_404(self.model, pk=pk, company=self.request.company)

    def get_initial(self):
        return {}

    def get_extra_context(self):
        return {}

    def after_save(self, instance):
        """Hook for recalculating totals etc. Runs inside the save transaction."""

    def build(self, data=None, instance=None):
        company = self.request.company
        form = self.form_class(data, instance=instance, company=company, initial=self.get_initial())
        formset = self.formset_class(
            data, instance=form.instance, form_kwargs={"company": company}, prefix="lines"
        )
        return form, formset

    def render_page(self, form, formset, instance):
        context = {
            "form": form,
            "formset": formset,
            "object": instance,
            "title": (f"Edit {instance}" if instance else self.title),
            "lines_title": self.lines_title,
        }
        context.update(self.get_extra_context())
        return render(self.request, self.template_name, context)

    def get(self, request, pk=None):
        instance = self.get_object()
        if instance is not None and not instance.is_editable:
            messages.error(request, f"{instance} can no longer be edited.")
            return redirect(instance.get_absolute_url())
        form, formset = self.build(instance=instance)
        return self.render_page(form, formset, instance)

    def post(self, request, pk=None):
        instance = self.get_object()
        if instance is not None and not instance.is_editable:
            messages.error(request, f"{instance} can no longer be edited.")
            return redirect(instance.get_absolute_url())
        form, formset = self.build(request.POST, instance)
        if form.is_valid() and formset.is_valid():
            try:
                with transaction.atomic():
                    obj = form.save(commit=False)
                    if not obj.pk:
                        obj.company = request.company
                        obj.created_by = request.user
                    obj.save()
                    formset.instance = obj
                    formset.save()
                    self.after_save(obj)
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"{obj} saved.")
                return redirect(obj.get_absolute_url())
        return self.render_page(form, formset, instance)


def item_price_map(items):
    """Data for the line editor (rendered with json_script) so picking an item pre-fills its price."""
    return {
        str(item.pk): {
            "PKR": str(item.sale_price_pkr),
            "USD": str(item.sale_price_usd),
            "cost": str(item.standard_cost),
            "unit": item.get_unit_display(),
        }
        for item in items
    }
