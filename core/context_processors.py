from django.conf import settings

from .currency import FOREIGN_CURRENCY_CHOICES, display_currency
from .rates import latest_rate

VERSIONED_ASSETS = ("css/erp.css", "js/erp.js")


def asset_version():
    """Changes whenever erp.css/erp.js change, so browsers never keep a stale cached copy.

    Production already gets hashed file names from the manifest storage; this matters in
    development, where an old cached stylesheet left new images unstyled (full width).
    """
    stamps = []
    for name in VERSIONED_ASSETS:
        path = settings.BASE_DIR / "static" / name
        stamps.append(int(path.stat().st_mtime) if path.exists() else 0)
    return max(stamps)


def erp_context(request):
    """Company + the user's chosen display currency and its latest rate, for every page."""
    context = {"app_name": "Siwak-e-Tahoor Solution ERP", "asset_version": asset_version()}
    company = getattr(request, "company", None)
    if company is None:
        return context
    code = display_currency(request)
    context.update(
        current_company=company,
        fx_code=code,
        fx=latest_rate(company, code),
        fx_choices=FOREIGN_CURRENCY_CHOICES,
    )
    return context
