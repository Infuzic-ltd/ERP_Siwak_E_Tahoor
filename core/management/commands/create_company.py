from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Company, UserProfile
from core.roles import sync_roles


class Command(BaseCommand):
    help = "Create a company with its first Administrator user (use this for a real, non-demo setup)."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--admin-username", required=True)
        parser.add_argument("--admin-password", required=True)
        parser.add_argument("--admin-email", default="")

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.filter(username=options["admin_username"]).exists():
            raise CommandError("That username already exists.")
        sync_roles()
        company = Company.objects.create(name=options["name"])
        user = User.objects.create_user(
            username=options["admin_username"],
            password=options["admin_password"],
            email=options["admin_email"],
        )
        # Deliberately not is_staff: Django admin is cross-company and reserved for platform superusers.
        UserProfile.objects.create(user=user, company=company)
        user.groups.add(Group.objects.get(name="Administrator"))
        self.stdout.write(self.style.SUCCESS(f"Created company '{company}' with administrator '{user.username}'."))
