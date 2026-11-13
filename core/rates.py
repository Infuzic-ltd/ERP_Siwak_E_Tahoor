"""Exchange-rate lookup and the daily auto-fetch."""
import json
import logging
import urllib.request
from decimal import Decimal

from django.conf import settings
from django.db.models import Max, Q
from django.utils import timezone

from .currency import BASE_CURRENCY, FOREIGN_CURRENCIES, RATE_PLACES
from .exceptions import BusinessRuleError
from .models import ExchangeRate, RateSource

logger = logging.getLogger(__name__)


def get_rate(company, currency, on_date=None):
    """PKR per unit of ``currency`` on ``on_date`` (latest rate on or before it)."""
    if currency == BASE_CURRENCY:
        return Decimal("1")
    on_date = on_date or timezone.localdate()
    rate = (
        ExchangeRate.objects.filter(company=company, currency=currency, date__lte=on_date)
        .order_by("-date")
        .values_list("rate", flat=True)
        .first()
    )
    if rate is None:
        raise BusinessRuleError(
            f"No {currency} exchange rate found on or before {on_date:%d %b %Y}. "
            "Add one under Finance → Exchange Rates."
        )
    return rate


def set_manual_rate(company, currency, date, rate, user=None):
    """Create or overwrite the rate for one day, marked MANUAL.

    The daily auto-fetch never replaces a manual rate, and documents that
    already locked a rate (confirmed orders, invoices, payments) keep it.
    """
    if currency == BASE_CURRENCY:
        raise BusinessRuleError("PKR is the base currency; its rate is always 1.")
    if rate is None or rate <= 0:
        raise BusinessRuleError("Rate must be greater than zero.")
    return ExchangeRate.objects.update_or_create(
        company=company,
        date=date,
        currency=currency,
        defaults={"rate": rate, "source": RateSource.MANUAL},
        create_defaults={"rate": rate, "source": RateSource.MANUAL, "created_by": user},
    )


def latest_rate(company, currency):
    """Most recent ExchangeRate row for ``currency`` (or None). One indexed query."""
    return ExchangeRate.objects.filter(company=company, currency=currency).order_by("-date").first()


def latest_rates(company):
    """{currency: ExchangeRate} with the most recent rate per foreign currency.

    Two queries however many currencies or years of history exist: the latest date per
    currency (grouped, uses idx_rate_lookup), then exactly those rows.
    """
    latest_dates = (
        ExchangeRate.objects.filter(company=company, currency__in=FOREIGN_CURRENCIES)
        .values("currency")
        .annotate(latest=Max("date"))
    )
    condition = Q()
    for row in latest_dates:
        condition |= Q(currency=row["currency"], date=row["latest"])
    if not condition:
        return {}
    return {rate.currency: rate for rate in ExchangeRate.objects.filter(condition, company=company)}


def fetch_market_rates():
    """Download today's rates. Returns {currency: PKR per unit}."""
    request = urllib.request.Request(
        settings.EXCHANGE_RATE_API_URL, headers={"User-Agent": "SiwakETahoorERP/1.0"}
    )
    with urllib.request.urlopen(request, timeout=settings.OUTBOUND_HTTP_TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read().decode("utf-8"))
    usd_rates = payload.get("rates") or {}
    if payload.get("base_code", "USD") != "USD" or BASE_CURRENCY not in usd_rates:
        raise BusinessRuleError("Exchange-rate service returned an unexpected response.")
    pkr_per_usd = Decimal(str(usd_rates[BASE_CURRENCY]))
    rates = {}
    for currency in FOREIGN_CURRENCIES:
        if currency in usd_rates and usd_rates[currency]:
            rates[currency] = (pkr_per_usd / Decimal(str(usd_rates[currency]))).quantize(RATE_PLACES)
    return rates


def store_rates(company, rates, on_date=None):
    """Save rates for today. A manual rate entered for the same day is never overwritten."""
    on_date = on_date or timezone.localdate()
    saved = 0
    for currency, rate in rates.items():
        existing = ExchangeRate.objects.filter(company=company, date=on_date, currency=currency).first()
        if existing and existing.source == RateSource.MANUAL:
            continue
        ExchangeRate.objects.update_or_create(
            company=company,
            date=on_date,
            currency=currency,
            defaults={"rate": rate, "source": RateSource.API},
        )
        saved += 1
    return saved
