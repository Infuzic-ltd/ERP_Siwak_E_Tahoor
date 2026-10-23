import logging

from django.core.management.base import BaseCommand

from core.exceptions import BusinessRuleError
from core.models import Company
from core.rates import fetch_market_rates, store_rates
from inventory.services import block_expired_batches
from notifications import events

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Daily automation: fetch USD/PKR rates, auto-block expired batches, alert on overdue "
        "invoices and send the owner's daily report. Schedule once a day (e.g. 9 PM)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--skip-rates", action="store_true")
        parser.add_argument("--skip-report", action="store_true")

    def handle(self, *args, **options):
        rates = None
        if not options["skip_rates"]:
            try:
                rates = fetch_market_rates()
            except (BusinessRuleError, OSError, ValueError) as exc:
                self.stderr.write(f"Rate fetch failed: {exc}")

        for company in Company.objects.filter(is_active=True):
            if rates:
                store_rates(company, rates)
            blocked = block_expired_batches(company)
            overdue = events.payment_due_alert(company)
            if not options["skip_report"]:
                events.daily_report(company)
            self.stdout.write(f"{company}: {blocked} batch(es) blocked, {overdue} overdue invoice(s).")
        self.stdout.write(self.style.SUCCESS("Daily jobs finished."))
