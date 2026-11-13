"""Receivables, payables, cash and FX logic. PKR is the books currency."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.currency import BASE_CURRENCY, round_money, to_base
from core.exceptions import BusinessRuleError
from core.rates import get_rate

from .models import CashAccount, Expense, LedgerEntry, LedgerEntryType, Payment, PaymentDirection

ZERO = Decimal("0")


def is_customer(party):
    return party._meta.model_name == "customer"


def _party_filter(party):
    return {"customer": party} if is_customer(party) else {"supplier": party}


def _balance_sign(party):
    # Customers owe us (debit balance); we owe suppliers (credit balance).
    return 1 if is_customer(party) else -1


def post_ledger_entry(*, company, party, date, entry_type, reference, currency, exchange_rate,
                      debit=ZERO, credit=ZERO, description="", user=None):
    if party.company_id != company.pk:
        raise BusinessRuleError("Party belongs to another company.")
    return LedgerEntry.objects.create(
        company=company,
        created_by=user,
        date=date,
        entry_type=entry_type,
        reference=reference,
        description=description,
        currency=currency,
        exchange_rate=exchange_rate,
        debit=round_money(debit),
        credit=round_money(credit),
        debit_pkr=to_base(debit, exchange_rate),
        credit_pkr=to_base(credit, exchange_rate),
        **_party_filter(party),
    )


def party_balances(party):
    """Outstanding balance per currency: [{currency, balance, balance_pkr}]."""
    sign = _balance_sign(party)
    rows = (
        LedgerEntry.objects.filter(company_id=party.company_id, **_party_filter(party))
        .values("currency")
        .annotate(debit=Sum("debit"), credit=Sum("credit"), debit_pkr=Sum("debit_pkr"), credit_pkr=Sum("credit_pkr"))
        .order_by("currency")
    )
    return [
        {
            "currency": row["currency"],
            "balance": sign * (row["debit"] - row["credit"]),
            "balance_pkr": sign * (row["debit_pkr"] - row["credit_pkr"]),
        }
        for row in rows
    ]


def ledger_statement(party, currency, date_from=None, date_to=None):
    """Running-balance statement in one currency for the given period."""
    sign = _balance_sign(party)
    entries = LedgerEntry.objects.filter(company_id=party.company_id, currency=currency, **_party_filter(party))
    opening = ZERO
    if date_from:
        before = entries.filter(date__lt=date_from).aggregate(debit=Sum("debit"), credit=Sum("credit"))
        opening = sign * ((before["debit"] or ZERO) - (before["credit"] or ZERO))
        entries = entries.filter(date__gte=date_from)
    if date_to:
        entries = entries.filter(date__lte=date_to)
    running, rows = opening, []
    for entry in entries.order_by("date", "id"):
        running += sign * (entry.debit - entry.credit)
        rows.append({"entry": entry, "balance": running})
    return {"opening": opening, "rows": rows, "closing": running}


def _validate_account_currency(account, currency):
    if account.currency != BASE_CURRENCY and account.currency != currency:
        raise BusinessRuleError(
            f"{account} holds {account.currency}; the amount must also be in {account.currency}."
        )


@transaction.atomic
def record_payment(*, company, user, direction, date, party, account, amount, currency, method,
                   exchange_rate=None, reference="", notes="", invoice=None, goods_receipt=None):
    """Customer receipt (IN) or supplier payment (OUT), posted to the party ledger.

    When linked to an invoice/bill, the difference between that document's
    locked rate and today's rate is stored as realised FX gain/loss.
    """
    from notifications import events  # local import: notifications depends on finance models

    amount = round_money(amount)
    if amount <= 0:
        raise BusinessRuleError("Amount must be greater than zero.")
    if account.company_id != company.pk or party.company_id != company.pk:
        raise BusinessRuleError("Account or party belongs to another company.")
    _validate_account_currency(account, currency)
    rate = exchange_rate or get_rate(company, currency, date)
    fx_gain_loss = ZERO

    if direction == PaymentDirection.IN:
        if not is_customer(party):
            raise BusinessRuleError("Receipts must be from a customer.")
        if invoice is not None:
            invoice = type(invoice).objects.select_for_update().get(pk=invoice.pk, company=company)
            if invoice.customer_id != party.pk:
                raise BusinessRuleError("This invoice belongs to a different customer.")
            if invoice.currency != currency:
                raise BusinessRuleError(f"Invoice {invoice} is in {invoice.currency}; receive it in {invoice.currency}.")
            if amount > invoice.outstanding:
                raise BusinessRuleError(f"Amount exceeds the invoice outstanding ({invoice.outstanding}).")
            fx_gain_loss = round_money(amount * (Decimal(rate) - invoice.exchange_rate))
    else:
        if is_customer(party):
            raise BusinessRuleError("Payments must be to a supplier.")
        if goods_receipt is not None:
            goods_receipt = type(goods_receipt).objects.select_for_update().get(pk=goods_receipt.pk, company=company)
            if goods_receipt.supplier_id != party.pk:
                raise BusinessRuleError("This bill belongs to a different supplier.")
            if goods_receipt.currency != currency:
                raise BusinessRuleError(f"Bill {goods_receipt} is in {goods_receipt.currency}.")
            if amount > goods_receipt.outstanding:
                raise BusinessRuleError(f"Amount exceeds the bill outstanding ({goods_receipt.outstanding}).")
            fx_gain_loss = round_money(amount * (goods_receipt.exchange_rate - Decimal(rate)))

    payment = Payment.objects.create(
        company=company,
        created_by=user,
        direction=direction,
        date=date,
        customer=party if direction == PaymentDirection.IN else None,
        supplier=party if direction == PaymentDirection.OUT else None,
        sales_invoice=invoice,
        goods_receipt=goods_receipt,
        account=account,
        method=method,
        amount=amount,
        currency=currency,
        exchange_rate=rate,
        amount_pkr=to_base(amount, rate),
        fx_gain_loss_pkr=fx_gain_loss,
        reference=reference,
        notes=notes,
    )
    linked = invoice or goods_receipt
    post_ledger_entry(
        company=company,
        party=party,
        date=date,
        entry_type=LedgerEntryType.RECEIPT if direction == PaymentDirection.IN else LedgerEntryType.PAYMENT,
        reference=payment.number,
        description=f"Against {linked}" if linked else (notes or payment.get_method_display()),
        currency=currency,
        exchange_rate=rate,
        debit=amount if direction == PaymentDirection.OUT else ZERO,
        credit=amount if direction == PaymentDirection.IN else ZERO,
        user=user,
    )
    if linked is not None:
        linked.amount_paid += amount
        linked.refresh_payment_status()
        linked.save(update_fields=["amount_paid", "payment_status", "updated_at"])
    if direction == PaymentDirection.IN:
        events.payment_received(payment)
    return payment


@transaction.atomic
def record_expense(*, company, user, date, category, description, account, amount, currency,
                   paid_to="", reference="", exchange_rate=None):
    if account.company_id != company.pk:
        raise BusinessRuleError("Account belongs to another company.")
    amount = round_money(amount)
    if amount <= 0:
        raise BusinessRuleError("Amount must be greater than zero.")
    _validate_account_currency(account, currency)
    rate = exchange_rate or get_rate(company, currency, date)
    return Expense.objects.create(
        company=company,
        created_by=user,
        date=date,
        category=category,
        description=description,
        paid_to=paid_to,
        account=account,
        amount=amount,
        currency=currency,
        exchange_rate=rate,
        amount_pkr=to_base(amount, rate),
        reference=reference,
    )


def account_balances(company):
    """Balance of every cash/bank account in its own currency (3 grouped queries)."""
    accounts = list(CashAccount.objects.filter(company=company).order_by("name"))
    payments = (
        Payment.objects.filter(company=company)
        .values("account_id", "direction")
        .annotate(amount=Sum("amount"), amount_pkr=Sum("amount_pkr"))
    )
    expenses = (
        Expense.objects.filter(company=company)
        .values("account_id")
        .annotate(amount=Sum("amount"), amount_pkr=Sum("amount_pkr"))
    )
    by_account = {account.pk: account for account in accounts}
    for account in accounts:
        account.inflow = account.outflow = ZERO

    def field_for(account):
        # PKR accounts accept any currency (converted); foreign accounts only their own.
        return "amount_pkr" if account.currency == BASE_CURRENCY else "amount"

    for row in payments:
        account = by_account.get(row["account_id"])
        if account is None:
            continue
        if row["direction"] == PaymentDirection.IN:
            account.inflow += row[field_for(account)]
        else:
            account.outflow += row[field_for(account)]
    for row in expenses:
        account = by_account.get(row["account_id"])
        if account is not None:
            account.outflow += row[field_for(account)]
    for account in accounts:
        account.balance = account.opening_balance + account.inflow - account.outflow
    return accounts


def default_statement_period(today=None):
    today = today or timezone.localdate()
    return today.replace(month=1, day=1), today
