from django import forms

from core.currency import CURRENCY_CHOICES
from core.forms import CompanyScopedModelForm, ErpForm
from partners.models import Customer, Supplier
from purchasing.models import GoodsReceipt
from sales.models import SalesInvoice

from .models import CashAccount, ExpenseCategory, LedgerEntryType, PaymentDirection, PaymentMethod, PaymentStatus


class OutstandingDocumentField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        party = getattr(obj, "customer", None) or getattr(obj, "supplier", None)
        return f"{obj.number} · {party} · {obj.currency} {obj.outstanding:,.2f} due"


class CashAccountForm(CompanyScopedModelForm):
    company_unique_fields = ("name",)

    class Meta:
        model = CashAccount
        fields = ["name", "account_type", "currency", "bank_name", "account_number", "opening_balance", "is_active"]


class PaymentForm(ErpForm):
    direction = forms.ChoiceField(choices=PaymentDirection.choices, widget=forms.HiddenInput)
    date = forms.DateField()
    customer = forms.ModelChoiceField(queryset=Customer.objects.all(), required=False)
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.all(), required=False)
    sales_invoice = OutstandingDocumentField(
        queryset=SalesInvoice.objects.all(), required=False, label="Against invoice (optional)"
    )
    goods_receipt = OutstandingDocumentField(
        queryset=GoodsReceipt.objects.all(), required=False, label="Against bill / GRN (optional)"
    )
    account = forms.ModelChoiceField(queryset=CashAccount.objects.all(), label="Cash / bank account")
    method = forms.ChoiceField(choices=PaymentMethod.choices)
    amount = forms.DecimalField(max_digits=18, decimal_places=2, min_value=0.01)
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES)
    exchange_rate = forms.DecimalField(
        max_digits=14, decimal_places=4, required=False, min_value=0.0001,
        help_text="PKR per unit. Blank = rate of the payment date.",
    )
    reference = forms.CharField(max_length=60, required=False, help_text="Cheque no. / bank ref / TT no.")
    notes = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sales_invoice"].queryset = (
            self.fields["sales_invoice"].queryset.exclude(payment_status=PaymentStatus.PAID).select_related("customer")
        )
        self.fields["goods_receipt"].queryset = (
            self.fields["goods_receipt"].queryset.exclude(payment_status=PaymentStatus.PAID).select_related("supplier")
        )
        direction = self.data.get("direction") or self.initial.get("direction")
        if direction == PaymentDirection.IN:
            for name in ("supplier", "goods_receipt"):
                self.fields.pop(name)
        else:
            for name in ("customer", "sales_invoice"):
                self.fields.pop(name)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("direction") == PaymentDirection.IN:
            invoice = cleaned.get("sales_invoice")
            if invoice and not cleaned.get("customer"):
                cleaned["customer"] = invoice.customer
            if not cleaned.get("customer"):
                self.add_error("customer", "Select the customer.")
        else:
            bill = cleaned.get("goods_receipt")
            if bill and not cleaned.get("supplier"):
                cleaned["supplier"] = bill.supplier
            if not cleaned.get("supplier"):
                self.add_error("supplier", "Select the supplier.")
        return cleaned


class ExpenseForm(ErpForm):
    date = forms.DateField()
    category = forms.ChoiceField(choices=ExpenseCategory.choices)
    description = forms.CharField(max_length=255)
    paid_to = forms.CharField(max_length=150, required=False)
    account = forms.ModelChoiceField(queryset=CashAccount.objects.all(), label="Paid from account")
    amount = forms.DecimalField(max_digits=18, decimal_places=2, min_value=0.01)
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES)
    exchange_rate = forms.DecimalField(max_digits=14, decimal_places=4, required=False, min_value=0.0001)
    reference = forms.CharField(max_length=60, required=False)


class LedgerAdjustmentForm(ErpForm):
    """Opening balances / manual corrections on a customer or supplier ledger."""

    entry_type = forms.ChoiceField(
        choices=[(LedgerEntryType.OPENING, "Opening Balance"), (LedgerEntryType.ADJUSTMENT, "Adjustment")]
    )
    date = forms.DateField()
    customer = forms.ModelChoiceField(queryset=Customer.objects.all(), required=False)
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.all(), required=False)
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES)
    exchange_rate = forms.DecimalField(max_digits=14, decimal_places=4, required=False, min_value=0.0001)
    debit = forms.DecimalField(max_digits=18, decimal_places=2, min_value=0, initial=0,
                               help_text="Customer owes us more / we paid supplier.")
    credit = forms.DecimalField(max_digits=18, decimal_places=2, min_value=0, initial=0,
                                help_text="Customer owes less / we owe supplier more.")
    description = forms.CharField(max_length=255)

    def clean(self):
        cleaned = super().clean()
        if bool(cleaned.get("customer")) == bool(cleaned.get("supplier")):
            raise forms.ValidationError("Select either a customer or a supplier.")
        if not (cleaned.get("debit") or cleaned.get("credit")):
            raise forms.ValidationError("Enter a debit or a credit amount.")
        return cleaned
