from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View

from core.currency import BASE_CURRENCY, CURRENCY_CODES
from core.exceptions import BusinessRuleError
from core.mixins import ScopedCreateView, ScopedDetailView, ScopedListView, ScopedPermissionMixin, ScopedUpdateView
from core.rates import get_rate
from core.tables import Column
from core.utils import parse_date
from partners.models import Customer, Supplier
from purchasing.models import GoodsReceipt
from sales.models import SalesInvoice

from . import services
from .forms import CashAccountForm, ExpenseForm, LedgerAdjustmentForm, PaymentForm
from .models import CashAccount, Expense, Payment, PaymentDirection


class CashAccountListView(ScopedPermissionMixin, View):
    permission_required = "finance.view_cashaccount"

    def get(self, request):
        accounts = services.account_balances(request.company)
        return render(request, "finance/account_list.html", {"title": "Cash & Bank Accounts", "accounts": accounts})


class CashAccountCreateView(ScopedCreateView):
    model = CashAccount
    form_class = CashAccountForm
    permission_required = "finance.add_cashaccount"
    title = "New Cash / Bank Account"
    success_url = reverse_lazy("cash_account_list")
    back_url_name = "cash_account_list"


class CashAccountUpdateView(ScopedUpdateView):
    model = CashAccount
    form_class = CashAccountForm
    permission_required = "finance.change_cashaccount"
    success_url = reverse_lazy("cash_account_list")
    back_url_name = "cash_account_list"


class PaymentListView(ScopedListView):
    model = Payment
    permission_required = "finance.view_payment"
    title = "Receipts & Payments"
    template_name = "finance/payment_list.html"
    search_fields = ("number", "customer__name", "supplier__name", "reference")
    status_field = "direction"
    select_related = ("customer", "supplier", "account")
    columns = (
        Column("Number", "number", link=True),
        Column("Date", "date", "date"),
        Column("Type", "get_direction_display"),
        Column("Party", "party"),
        Column("Account", "account.name"),
        Column("Amount", "amount", "money", align="end"),
        Column("Amount (PKR)", "amount_pkr", "pkr", align="end"),
        Column("FX Gain/(Loss)", "fx_gain_loss_pkr", "pkr", align="end"),
    )


class PaymentCreateView(ScopedPermissionMixin, View):
    permission_required = "finance.add_payment"
    template_name = "core/generic_form.html"

    def initial_data(self, request):
        direction = request.GET.get("direction", PaymentDirection.IN)
        initial = {"direction": direction, "date": timezone.localdate(), "currency": BASE_CURRENCY}
        invoice_id, receipt_id = request.GET.get("invoice"), request.GET.get("receipt")
        if invoice_id:
            invoice = get_object_or_404(SalesInvoice, pk=invoice_id, company=request.company)
            initial.update(direction=PaymentDirection.IN, customer=invoice.customer, sales_invoice=invoice,
                           amount=invoice.outstanding, currency=invoice.currency)
        elif receipt_id:
            receipt = get_object_or_404(GoodsReceipt, pk=receipt_id, company=request.company)
            initial.update(direction=PaymentDirection.OUT, supplier=receipt.supplier, goods_receipt=receipt,
                           amount=receipt.outstanding, currency=receipt.currency)
        return initial

    def title_for(self, direction):
        return "Receive Payment from Customer" if direction == PaymentDirection.IN else "Pay Supplier"

    def get(self, request):
        initial = self.initial_data(request)
        form = PaymentForm(initial=initial, company=request.company)
        return render(request, self.template_name, {"form": form, "title": self.title_for(initial["direction"])})

    def post(self, request):
        form = PaymentForm(request.POST, company=request.company)
        if form.is_valid():
            data = form.cleaned_data
            direction = data["direction"]
            try:
                payment = services.record_payment(
                    company=request.company,
                    user=request.user,
                    direction=direction,
                    date=data["date"],
                    party=data["customer"] if direction == PaymentDirection.IN else data["supplier"],
                    account=data["account"],
                    amount=data["amount"],
                    currency=data["currency"],
                    exchange_rate=data["exchange_rate"],
                    method=data["method"],
                    reference=data["reference"],
                    notes=data["notes"],
                    invoice=data.get("sales_invoice"),
                    goods_receipt=data.get("goods_receipt"),
                )
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"{payment.number} recorded.")
                return redirect(payment.get_absolute_url())
        return render(request, self.template_name, {"form": form, "title": self.title_for(request.POST.get("direction"))})


class PaymentDetailView(ScopedDetailView):
    model = Payment
    permission_required = "finance.view_payment"
    template_name = "finance/payment_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("customer", "supplier", "account", "sales_invoice", "goods_receipt")


class ExpenseListView(ScopedListView):
    model = Expense
    permission_required = "finance.view_expense"
    title = "Expenses"
    search_fields = ("number", "description", "paid_to", "reference")
    status_field = "category"
    select_related = ("account",)
    create_url_name = "expense_create"
    create_permission = "finance.add_expense"
    create_label = "New Expense"
    columns = (
        Column("Number", "number"),
        Column("Date", "date", "date"),
        Column("Category", "get_category_display"),
        Column("Description", "description"),
        Column("Paid To", "paid_to"),
        Column("Account", "account.name"),
        Column("Amount", "amount", "money", align="end"),
        Column("Amount (PKR)", "amount_pkr", "pkr", align="end"),
    )


class ExpenseCreateView(ScopedPermissionMixin, View):
    permission_required = "finance.add_expense"
    template_name = "core/generic_form.html"

    def get(self, request):
        form = ExpenseForm(company=request.company, initial={"date": timezone.localdate(), "currency": BASE_CURRENCY})
        return render(request, self.template_name, {"form": form, "title": "New Expense"})

    def post(self, request):
        form = ExpenseForm(request.POST, company=request.company)
        if form.is_valid():
            try:
                expense = services.record_expense(company=request.company, user=request.user, **form.cleaned_data)
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Expense {expense.number} recorded.")
                return redirect("expense_list")
        return render(request, self.template_name, {"form": form, "title": "New Expense"})


class LedgerView(ScopedPermissionMixin, View):
    """Customer / supplier account statement with running balance."""

    permission_required = "finance.view_ledgerentry"

    def get(self, request, party_type, pk):
        model = Customer if party_type == "customer" else Supplier
        party = get_object_or_404(model, pk=pk, company=request.company)
        default_from, default_to = services.default_statement_period()
        date_from = parse_date(request.GET.get("from"), default_from)
        date_to = parse_date(request.GET.get("to"), default_to)
        currency = request.GET.get("currency") or party.currency
        if currency not in CURRENCY_CODES:
            currency = party.currency
        statement = services.ledger_statement(party, currency, date_from, date_to)
        return render(
            request,
            "finance/ledger.html",
            {
                "title": f"Ledger — {party.name}",
                "party": party,
                "party_type": party_type,
                "statement": statement,
                "balances": services.party_balances(party),
                "currency": currency,
                "currencies": CURRENCY_CODES,
                "date_from": date_from,
                "date_to": date_to,
            },
        )


class LedgerAdjustmentView(ScopedPermissionMixin, View):
    permission_required = "finance.add_ledgerentry"
    template_name = "core/generic_form.html"
    title = "Opening Balance / Ledger Adjustment"

    def get(self, request):
        form = LedgerAdjustmentForm(company=request.company, initial={"date": timezone.localdate(), "currency": BASE_CURRENCY})
        return render(request, self.template_name, {"form": form, "title": self.title})

    def post(self, request):
        form = LedgerAdjustmentForm(request.POST, company=request.company)
        if form.is_valid():
            data = form.cleaned_data
            party = data["customer"] or data["supplier"]
            try:
                rate = data["exchange_rate"] or get_rate(request.company, data["currency"], data["date"])
                services.post_ledger_entry(
                    company=request.company, party=party, date=data["date"], entry_type=data["entry_type"],
                    reference="ADJ", description=data["description"], currency=data["currency"],
                    exchange_rate=rate, debit=data["debit"], credit=data["credit"], user=request.user,
                )
            except BusinessRuleError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, "Ledger entry posted.")
                party_type = "customer" if data["customer"] else "supplier"
                return redirect("ledger", party_type=party_type, pk=party.pk)
        return render(request, self.template_name, {"form": form, "title": self.title})
