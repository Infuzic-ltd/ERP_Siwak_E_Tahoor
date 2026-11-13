from django.conf import settings
from django.db import models
from django.urls import reverse

from .currency import BASE_CURRENCY, CURRENCY_CHOICES
from .validators import validate_image_size


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Company(TimeStampedModel):
    """A tenant. Every business record belongs to exactly one company."""

    name = models.CharField(max_length=150)
    legal_name = models.CharField(max_length=200, blank=True)
    tagline = models.CharField(max_length=150, blank=True)
    logo = models.ImageField(
        upload_to="logos/", blank=True, validators=[validate_image_size],
        help_text="PNG or JPG, max 2 MB. Shown in the sidebar and on printed documents.",
    )
    ntn = models.CharField("NTN / Tax No.", max_length=50, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    country = models.CharField(max_length=80, default="Pakistan")
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    website = models.CharField(max_length=150, blank=True)
    base_currency = models.CharField(
        max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY, editable=False
    )
    batch_expiry_months = models.PositiveSmallIntegerField(
        default=6, help_text="Default shelf life used to compute batch expiry dates."
    )
    expiry_alert_days = models.PositiveSmallIntegerField(
        default=30, help_text="Warn about batches expiring within this many days."
    )
    dead_stock_days = models.PositiveSmallIntegerField(
        default=90, help_text="Items with no movement for this many days count as dead stock."
    )
    owner_whatsapp = models.CharField(
        max_length=20, blank=True, help_text="Receives the daily sales & profit report. Format: 923001234567"
    )
    notify_whatsapp_numbers = models.CharField(
        max_length=255, blank=True, help_text="Team WhatsApp numbers for alerts, comma separated."
    )
    notify_emails = models.CharField(
        max_length=255, blank=True, help_text="Team email addresses for alerts, comma separated."
    )
    whatsapp_phone_number_id = models.CharField(
        max_length=40,
        blank=True,
        help_text="WhatsApp Cloud API phone number ID that receives catalog orders for this company.",
    )
    bank_details = models.TextField(blank=True, help_text="Printed on export invoices.")
    invoice_terms = models.TextField(blank=True, help_text="Terms & conditions printed on invoices.")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "companies"
        constraints = [
            models.UniqueConstraint(
                fields=["whatsapp_phone_number_id"],
                condition=~models.Q(whatsapp_phone_number_id=""),
                name="uniq_company_whatsapp_number_id",
            )
        ]
        permissions = [
            ("view_reports", "Can view operational reports"),
            ("view_financial_reports", "Can view financial reports"),
            ("manage_users", "Can manage company users"),
            ("manage_settings", "Can manage company settings"),
        ]

    def __str__(self):
        return self.name

    @staticmethod
    def _split(value):
        return [part.strip() for part in value.split(",") if part.strip()]

    @property
    def team_whatsapp_list(self):
        return self._split(self.notify_whatsapp_numbers)

    @property
    def team_email_list(self):
        return self._split(self.notify_emails)


class CompanyScopedModel(TimeStampedModel):
    """Base for all tenant data. Views must always filter by ``company``."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        editable=False,
    )

    class Meta:
        abstract = True


class UserProfile(TimeStampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="members")
    phone = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f"{self.user} @ {self.company}"


class DocumentSequence(models.Model):
    """Gap-free counters for document numbers (SO-2026-0001, CUST-0001 ...)."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=20)
    year = models.PositiveSmallIntegerField(help_text="0 for sequences that never reset.")
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "key", "year"], name="uniq_doc_sequence"),
        ]

    def __str__(self):
        return f"{self.key}/{self.year}: {self.last_value}"


class NumberingScheme(models.Model):
    """A company's own format for one document series (overrides the defaults in core.numbering)."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=20)
    prefix = models.CharField(max_length=12, blank=True)
    separator = models.CharField(max_length=2, blank=True, default="-")
    include_year = models.BooleanField(default=True, help_text="Adds the year and restarts the count every year.")
    padding = models.PositiveSmallIntegerField(default=4, help_text="Digits, e.g. 3 → 001.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "key"], name="uniq_numbering_scheme")]

    def __str__(self):
        return f"{self.company} {self.key}"


class RateSource(models.TextChoices):
    MANUAL = "MANUAL", "Manual"
    API = "API", "Auto (daily fetch)"


class ExchangeRate(CompanyScopedModel):
    """PKR value of one unit of a foreign currency on a given date."""

    date = models.DateField()
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES)
    rate = models.DecimalField(max_digits=14, decimal_places=4, help_text="PKR per 1 unit of currency")
    source = models.CharField(max_length=10, choices=RateSource.choices, default=RateSource.MANUAL)

    class Meta:
        ordering = ["-date", "currency"]
        constraints = [
            models.UniqueConstraint(fields=["company", "date", "currency"], name="uniq_rate_per_day"),
        ]
        indexes = [models.Index(fields=["company", "currency", "-date"], name="idx_rate_lookup")]

    def __str__(self):
        return f"1 {self.currency} = {self.rate} PKR ({self.date})"

    def get_absolute_url(self):
        return reverse("exchange_rate_list")
