from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Company
from core.roles import make_company_admin


class Command(BaseCommand):
    help = (
        "Create a company and make a user its Administrator (use this for a real, non-demo setup). "
        "If the username already exists (e.g. made with createsuperuser) that user is linked instead."
    )

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--admin-username", required=True)
        parser.add_argument("--admin-password", help="Required only when creating a new user.")
        parser.add_argument("--admin-email", default="")

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(username=options["admin_username"]).first()
        if user is None:
            if not options["admin_password"]:
                raise CommandError("--admin-password is required to create a new user.")
            # Deliberately not is_staff: Django admin is cross-company and reserved for platform superusers.
            user = User.objects.create_user(
                username=options["admin_username"],
                password=options["admin_password"],
                email=options["admin_email"],
            )
        company = Company.objects.create(name=options["name"])
        make_company_admin(user, company)
        self.stdout.write(self.style.SUCCESS(f"Company '{company}' created; '{user.username}' is its administrator."))
