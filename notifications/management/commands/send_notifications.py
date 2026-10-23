from django.core.management.base import BaseCommand

from notifications.services import retry_pending


class Command(BaseCommand):
    help = "Send queued notifications and retry failed ones (schedule every few minutes)."

    def handle(self, *args, **options):
        results = retry_pending()
        self.stdout.write(self.style.SUCCESS(f"Processed {len(results)} notification(s)."))
