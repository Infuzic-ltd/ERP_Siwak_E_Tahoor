from django.db import models
from django.urls import reverse

from core.currency import BASE_CURRENCY, CURRENCY_CHOICES
from core.models import CompanyScopedModel
from core.numbering import next_number


class Party(CompanyScopedModel):
    numbering_key = None  # series key in core.numbering.DOCUMENT_TYPES

    code = models.CharField(max_length=20, blank=True, help_text="Auto-generated if left blank.")
    name = models.CharField(max_length=150)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    whatsapp = models.CharField(max_length=20, blank=True, help_text="International format, e.g. 923001234567")
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    country = models.CharField(max_length=80, default="Pakistan")
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default=BASE_CURRENCY)
    ntn = models.CharField("NTN / Tax No.", max_length=50, blank=True)
    payment_terms_days = models.PositiveSmallIntegerField(default=30)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = next_number(self.company, self.numbering_key)
        super().save(*args, **kwargs)


class Customer(Party):
    numbering_key = "CUST"

    credit_limit = models.DecimalField(
        max_digits=18, decimal_places=2, default=0, help_text="In PKR. 0 means no limit."
    )

    class Meta(Party.Meta):
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_customer_code")]
        indexes = [models.Index(fields=["company", "name"], name="idx_customer_name")]

    def get_absolute_url(self):
        return reverse("customer_detail", args=[self.pk])


class Supplier(Party):
    numbering_key = "SUP"

    lead_time_days = models.PositiveSmallIntegerField(default=7, help_text="Typical days from PO to delivery.")
    is_international = models.BooleanField(default=False)

    class Meta(Party.Meta):
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_supplier_code")]
        indexes = [models.Index(fields=["company", "name"], name="idx_supplier_name")]

    def get_absolute_url(self):
        return reverse("supplier_detail", args=[self.pk])
