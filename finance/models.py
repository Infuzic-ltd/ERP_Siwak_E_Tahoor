from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.currency import BASE_CURRENCY, CURRENCY_CHOICES
from core.models import CompanyScopedModel
from core.numbering import next_number


class PaymentStatus(models.TextChoices):
    UNPAID = "UNPAID", "Unpaid"
    PARTIAL = "PARTIAL", "Partially Paid"
    PAID = "PAID", "Paid"


class PayableDocumentMixin(models.Model):
    """Shared amount_paid/payment_status logic for invoices and supplier bills."""

    amount_paid = models.DecimalField(max_digits=18, decimal_places=2, default=0, editable=False)
    payment_status = models.CharField(
        max_length=8, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID, editable=False
    )

    class Meta:
        abstract = True

    @property
    def outstanding(self):
        return self.total - self.amount_paid

    def refresh_payment_status(self):
        if self.amount_paid >= self.total:
            self.payment_status = PaymentStatus.PAID
        elif self.amount_paid > 0:
            self.payment_status = PaymentStatus.PARTIAL
        else:
            self.payment_status = PaymentStatus.UNPAID


class AccountType(models.TextChoices):
    CASH = "CASH", "Cash in Hand"
    BANK = "BANK", "Bank Account"
    WALLET = "WALLET", "Mobile Wallet"


class CashAccount(CompanyScopedModel):
    name = models.CharField(max_length=100)
    account_type = models.CharField(max_length=10, choices=AccountType.choices, default=AccountType.BANK)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    bank_name = models.CharField(max_length=100, blank=True)
    account_number = models.CharField(max_length=50, blank=True, help_text="IBAN / account no.")
    opening_balance = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["company", "name"], name="uniq_cash_account_name")]

    def __str__(self):
        return f"{self.name} ({self.currency})"

    def get_absolute_url(self):
        return reverse("cash_account_edit", args=[self.pk])


class PaymentDirection(models.TextChoices):
    IN = "IN", "Receipt from Customer"
    OUT = "OUT", "Payment to Supplier"


class PaymentMethod(models.TextChoices):
    CASH = "CASH", "Cash"
    BANK = "BANK", "Bank Transfer"
    CHEQUE = "CHEQUE", "Cheque"
    ONLINE = "ONLINE", "Online / Wallet"


class Payment(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    direction = models.CharField(max_length=3, choices=PaymentDirection.choices)
    date = models.DateField(default=timezone.localdate)
    customer = models.ForeignKey(
        "partners.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="payments"
    )
    supplier = models.ForeignKey(
        "partners.Supplier", on_delete=models.PROTECT, null=True, blank=True, related_name="payments"
    )
    sales_invoice = models.ForeignKey(
        "sales.SalesInvoice", on_delete=models.PROTECT, null=True, blank=True, related_name="payments"
    )
    goods_receipt = models.ForeignKey(
        "purchasing.GoodsReceipt", on_delete=models.PROTECT, null=True, blank=True, related_name="payments"
    )
    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.BANK)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(max_digits=14, decimal_places=4, default=1)
    amount_pkr = models.DecimalField(max_digits=18, decimal_places=2)
    fx_gain_loss_pkr = models.DecimalField(
        "FX gain/(loss) PKR", max_digits=18, decimal_places=2, default=0,
        help_text="Difference between the invoice/bill rate and the payment-day rate.",
    )
    reference = models.CharField(max_length=60, blank=True, help_text="Cheque no., bank ref, TT no.")
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="uniq_payment_number"),
            models.CheckConstraint(
                condition=(
                    Q(direction="IN", customer__isnull=False, supplier__isnull=True)
                    | Q(direction="OUT", supplier__isnull=False, customer__isnull=True)
                ),
                name="payment_party_matches_direction",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
        ]
        indexes = [models.Index(fields=["company", "date"], name="idx_payment_date")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("payment_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            prefix = "RCV" if self.direction == PaymentDirection.IN else "PAY"
            self.number = next_number(self.company, prefix, on_date=self.date)
        super().save(*args, **kwargs)

    @property
    def party(self):
        return self.customer or self.supplier


class ExpenseCategory(models.TextChoices):
    RENT = "RENT", "Rent"
    SALARIES = "SALARIES", "Salaries & Wages"
    UTILITIES = "UTILITIES", "Utilities"
    FREIGHT = "FREIGHT", "Freight & Shipping"
    CUSTOMS = "CUSTOMS", "Customs & Duties"
    MARKETING = "MARKETING", "Marketing"
    OFFICE = "OFFICE", "Office & Admin"
    BANK = "BANK", "Bank Charges"
    TRAVEL = "TRAVEL", "Travel"
    OTHER = "OTHER", "Other"


class Expense(CompanyScopedModel):
    number = models.CharField(max_length=30, blank=True)
    date = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=12, choices=ExpenseCategory.choices)
    description = models.CharField(max_length=255)
    paid_to = models.CharField(max_length=150, blank=True)
    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="expenses")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(max_digits=14, decimal_places=4, default=1)
    amount_pkr = models.DecimalField(max_digits=18, decimal_places=2)
    reference = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="uniq_expense_number"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
        ]
        indexes = [models.Index(fields=["company", "date"], name="idx_expense_date")]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("expense_list")

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = next_number(self.company, "EXP", on_date=self.date)
        super().save(*args, **kwargs)


class LedgerEntryType(models.TextChoices):
    OPENING = "OPENING", "Opening Balance"
    INVOICE = "INVOICE", "Sales Invoice"
    RECEIPT = "RECEIPT", "Receipt"
    BILL = "BILL", "Purchase Bill (GRN)"
    PAYMENT = "PAYMENT", "Payment"
    ADJUSTMENT = "ADJUSTMENT", "Adjustment"


class LedgerEntry(CompanyScopedModel):
    """Customer/supplier sub-ledger. Customer balance = debit − credit; supplier = credit − debit."""

    date = models.DateField()
    customer = models.ForeignKey(
        "partners.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries"
    )
    supplier = models.ForeignKey(
        "partners.Supplier", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries"
    )
    entry_type = models.CharField(max_length=12, choices=LedgerEntryType.choices)
    reference = models.CharField(max_length=50)
    description = models.CharField(max_length=255, blank=True)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    exchange_rate = models.DecimalField(max_digits=14, decimal_places=4, default=1)
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    debit_pkr = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credit_pkr = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        ordering = ["date", "id"]
        verbose_name_plural = "ledger entries"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(customer__isnull=False, supplier__isnull=True) | Q(customer__isnull=True, supplier__isnull=False)
                ),
                name="ledger_exactly_one_party",
            )
        ]
        indexes = [
            models.Index(fields=["company", "customer", "date"], name="idx_ledger_customer"),
            models.Index(fields=["company", "supplier", "date"], name="idx_ledger_supplier"),
        ]

    def __str__(self):
        return f"{self.reference} {self.debit or self.credit}"
