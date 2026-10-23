from django.core.management.base import BaseCommand

from core.roles import sync_roles


class Command(BaseCommand):
    help = "Create or refresh the ERP role groups (Administrator, Manager, Sales, Purchase, Store, Accounts)."

    def handle(self, *args, **options):
        for role, count in sync_roles().items():
            self.stdout.write(f"  {role}: {count} permissions")
        self.stdout.write(self.style.SUCCESS("Roles are up to date."))
