from .rates import latest_rate


def erp_context(request):
    """Company + latest USD rate for the top bar on every page."""
    company = getattr(request, "company", None)
    if company is None:
        return {"app_name": "Siwak-e-Tahoor Solution ERP"}
    return {
        "app_name": "Siwak-e-Tahoor Solution ERP",
        "current_company": company,
        "usd_rate": latest_rate(company, "USD"),
    }
