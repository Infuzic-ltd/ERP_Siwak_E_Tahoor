"""Role-based access: each role is a Django Group with a curated permission set.

Patterns are ``app_label.codename`` globs. Re-run ``manage.py setup_roles``
after adding models or permissions so the groups pick them up.
"""
from fnmatch import fnmatch

from django.contrib.auth.models import Group, Permission

from .models import UserProfile

ERP_APPS = [
    "core",
    "partners",
    "inventory",
    "production",
    "sales",
    "purchasing",
    "logistics",
    "finance",
    "notifications",
]

ROLE_PERMISSIONS = {
    "Administrator": ["*.*"],
    "Manager": ["*.*", "!core.manage_users", "!core.manage_settings"],
    "Sales": [
        "partners.*customer",
        "sales.*",
        "logistics.*",
        "inventory.view_*",
        "production.view_*",
        "finance.view_ledgerentry",
        "notifications.view_*",
        "core.view_reports",
        "core.view_exchangerate",
    ],
    "Purchase": [
        "partners.*supplier",
        "purchasing.*",
        "!purchasing.receive_purchaseorder",
        "logistics.*",
        "inventory.view_*",
        "production.view_*",
        "notifications.view_*",
        "core.view_reports",
        "core.view_exchangerate",
    ],
    "Store": [
        "inventory.*",
        "production.*",
        "purchasing.view_*",
        "purchasing.receive_purchaseorder",
        "purchasing.add_goodsreceipt",
        "sales.view_*",
        "sales.dispatch_salesorder",
        "sales.add_deliverynote",
        "logistics.*",
        "partners.view_*",
        "core.view_reports",
    ],
    "Accounts": [
        "finance.*",
        "core.*exchangerate",
        "core.view_reports",
        "core.view_financial_reports",
        "partners.view_*",
        "sales.view_*",
        "purchasing.view_*",
        "inventory.view_*",
        "production.view_*",
        "logistics.view_*",
        "notifications.view_*",
    ],
}
ROLE_NAMES = list(ROLE_PERMISSIONS)


def _permission_matches(permission, patterns):
    key = f"{permission.content_type.app_label}.{permission.codename}"
    allowed = any(fnmatch(key, p) for p in patterns if not p.startswith("!"))
    denied = any(fnmatch(key, p[1:]) for p in patterns if p.startswith("!"))
    return allowed and not denied


def make_company_admin(user, company):
    """Link ``user`` to ``company`` with the Administrator role (moves them if already linked elsewhere)."""
    sync_roles()
    UserProfile.objects.update_or_create(user=user, defaults={"company": company})
    user.groups.remove(*Group.objects.filter(name__in=ROLE_NAMES))
    user.groups.add(Group.objects.get(name="Administrator"))


def sync_roles():
    """Create/refresh role groups. Safe to run repeatedly."""
    permissions = list(
        Permission.objects.filter(content_type__app_label__in=ERP_APPS).select_related("content_type")
    )
    summary = {}
    for role, patterns in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role)
        granted = [p for p in permissions if _permission_matches(p, patterns)]
        group.permissions.set(granted)
        summary[role] = len(granted)
    return summary
