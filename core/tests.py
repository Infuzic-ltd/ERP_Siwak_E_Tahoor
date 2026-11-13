import datetime
import os
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.exceptions import BusinessRuleError
from core.models import ExchangeRate, RateSource
from core.numbering import next_number
from core.rates import get_rate, store_rates
from core.testing import ErpWorld
from core.utils import add_months
from partners.models import Customer
from sales.models import SalesOrder, SalesOrderLine
from sales.services import confirm_order


class UtilityTests(TestCase):
    def test_add_months_clamps_to_month_end(self):
        self.assertEqual(add_months(datetime.date(2026, 8, 31), 6), datetime.date(2027, 2, 28))
        self.assertEqual(add_months(datetime.date(2026, 1, 15), -2), datetime.date(2025, 11, 15))


class NumberingTests(TestCase):
    def test_sequences_are_per_company_and_year(self):
        a, b = ErpWorld("A", "a"), ErpWorld("B", "b")
        day = datetime.date(2026, 5, 1)
        self.assertEqual(next_number(a.company, "SO", on_date=day), "SO-2026-0001")
        self.assertEqual(next_number(a.company, "SO", on_date=day), "SO-2026-0002")
        self.assertEqual(next_number(b.company, "SO", on_date=day), "SO-2026-0001")
        self.assertEqual(next_number(a.company, "SO", on_date=datetime.date(2027, 1, 1)), "SO-2027-0001")
        self.assertEqual(next_number(a.company, "CUST"), "CUST-0003")  # 2 customers in fixture


class CustomNumberingTests(TestCase):
    """Users set each series' format and next number; numbers stay unique."""

    def setUp(self):
        self.w = ErpWorld()
        self.client.login(username="admin", password="pass-12345")

    def save(self, key, **overrides):
        data = {"prefix": "INV", "separator": "-", "padding": "3", "next_value": "1"}
        data.update(overrides)
        return self.client.post(reverse("numbering_edit", args=[key]), data)

    def test_invoice_series_inv_001(self):
        self.assertRedirects(self.save("INV"), reverse("numbering_list"))
        self.assertEqual(next_number(self.w.company, "INV"), "INV-001")
        self.assertEqual(next_number(self.w.company, "INV"), "INV-002")

    def test_continue_from_old_system_and_custom_format(self):
        self.save("CUST", prefix="st/c", separator="/", padding="5", next_value="500")
        customer = Customer.objects.create(company=self.w.company, name="New buyer")
        self.assertEqual(customer.code, "ST/C/00500")
        self.save("SO", prefix="SO", include_year="on", padding="4", next_value="1")
        self.assertEqual(next_number(self.w.company, "SO"), f"SO-{self.w.today.year}-0001")

    def test_used_numbers_are_skipped_never_duplicated(self):
        Customer.objects.create(company=self.w.company, name="Existing", code="C-002")
        self.save("CUST", prefix="C", padding="3", next_value="2")
        self.assertEqual(Customer.objects.create(company=self.w.company, name="Next").code, "C-003")

    def test_other_companies_keep_their_own_series(self):
        other = ErpWorld("Other", "other")
        self.save("INV")
        self.assertEqual(next_number(other.company, "INV"), f"INV-{other.today.year}-0001")

    def test_invalid_input_rejected_and_permission_required(self):
        self.assertEqual(self.save("INV", prefix="IN V").status_code, 200)  # spaces not allowed
        self.assertEqual(self.save("INV", next_value="0").status_code, 200)
        self.assertEqual(self.client.get(reverse("numbering_edit", args=["NOPE"])).status_code, 404)
        ErpWorld("Sales Co", "sales_user", role="Sales")
        self.client.login(username="sales_user", password="pass-12345")
        self.assertEqual(self.client.get(reverse("numbering_list")).status_code, 403)


class ExchangeRateTests(TestCase):
    def setUp(self):
        self.world = ErpWorld()

    def test_rate_on_or_before_date(self):
        company, today = self.world.company, self.world.today
        self.assertEqual(get_rate(company, "PKR"), Decimal("1"))
        self.assertEqual(get_rate(company, "USD", today), Decimal("278.4500"))
        self.assertEqual(get_rate(company, "USD", today - datetime.timedelta(days=1)), Decimal("275.0000"))
        with self.assertRaises(BusinessRuleError):
            get_rate(company, "USD", today - datetime.timedelta(days=365))

    def test_auto_fetch_never_overwrites_manual_rate(self):
        saved = store_rates(self.world.company, {"USD": Decimal("300"), "GBP": Decimal("350")})
        self.assertEqual(saved, 1)  # today's USD was entered manually
        self.assertEqual(get_rate(self.world.company, "USD"), Decimal("278.4500"))
        self.assertEqual(get_rate(self.world.company, "GBP"), Decimal("350"))


class UserDefinedRateTests(TestCase):
    """The user can set or edit the USD rate; locked documents are never affected."""

    def setUp(self):
        self.w = ErpWorld()
        self.client.login(username="admin", password="pass-12345")

    def set_rate(self, rate, date=None, currency="USD"):
        return self.client.post(reverse("exchange_rate_create"),
                                {"currency": currency, "date": date or self.w.today, "rate": rate})

    def test_set_rate_overwrites_auto_fetched_rate_for_same_day(self):
        store_rates(self.w.company, {"GBP": Decimal("350")})
        response = self.set_rate("355.5", currency="GBP")
        self.assertRedirects(response, reverse("exchange_rate_list"))
        rate = ExchangeRate.objects.get(company=self.w.company, currency="GBP", date=self.w.today)
        self.assertEqual((rate.rate, rate.source), (Decimal("355.5000"), RateSource.MANUAL))
        store_rates(self.w.company, {"GBP": Decimal("360")})  # next daily auto-fetch
        self.assertEqual(get_rate(self.w.company, "GBP"), Decimal("355.5000"))

    def test_edit_rate_keeps_confirmed_orders_locked(self):
        confirmed = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer, currency="USD")
        SalesOrderLine.objects.create(order=confirmed, item=self.w.product, quantity=1, unit_price=24)
        confirm_order(confirmed, self.w.user)
        draft = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer, currency="USD")
        SalesOrderLine.objects.create(order=draft, item=self.w.product, quantity=1, unit_price=24)

        today_rate = ExchangeRate.objects.get(company=self.w.company, currency="USD", date=self.w.today)
        self.client.post(reverse("exchange_rate_edit", args=[today_rate.pk]), {"rate": "281"})
        today_rate.refresh_from_db()
        self.assertEqual(today_rate.rate, Decimal("281.0000"))

        confirmed.refresh_from_db()
        self.assertEqual(confirmed.exchange_rate, Decimal("278.4500"))
        draft, _ = confirm_order(draft, self.w.user)
        self.assertEqual(draft.exchange_rate, Decimal("281.0000"))

    def test_invalid_rates_are_rejected(self):
        self.assertEqual(self.set_rate("0").status_code, 200)
        self.assertEqual(self.set_rate("280", date=self.w.today + datetime.timedelta(days=1)).status_code, 200)
        self.assertEqual(self.set_rate("280", currency="PKR").status_code, 200)
        self.assertEqual(get_rate(self.w.company, "USD"), Decimal("278.4500"))

    def test_other_company_rate_cannot_be_edited(self):
        other = ErpWorld("Other", "other")
        foreign = ExchangeRate.objects.filter(company=other.company).first()
        response = self.client.post(reverse("exchange_rate_edit", args=[foreign.pk]), {"rate": "1"})
        self.assertEqual(response.status_code, 404)

    def test_sales_role_can_view_but_not_change_rates(self):
        ErpWorld("Sales Co", "sales_user", role="Sales")
        self.client.login(username="sales_user", password="pass-12345")
        self.assertEqual(self.client.get(reverse("exchange_rate_list")).status_code, 200)
        self.assertEqual(self.set_rate("300").status_code, 403)


class FreshInstallTests(TestCase):
    """A fresh clone has an empty database: `createsuperuser` must lead to a working ERP, not a 403."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        self.superuser = get_user_model().objects.create_superuser("boss", password="pass-12345")
        self.client.login(username="boss", password="pass-12345")

    def test_superuser_without_company_is_sent_to_setup(self):
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("company_setup"))
        self.assertRedirects(self.client.get(reverse("sales_order_list")), reverse("company_setup"))

    def test_setup_creates_company_and_opens_dashboard(self):
        response = self.client.post(reverse("company_setup"), {"action": "create", "name": "Siwak-e-Tahoor"})
        self.assertRedirects(response, reverse("dashboard"))
        self.superuser.refresh_from_db()
        self.assertEqual(self.superuser.profile.company.name, "Siwak-e-Tahoor")
        self.assertTrue(self.superuser.groups.filter(name="Administrator").exists())
        self.assertEqual(self.client.get(reverse("sales_order_list")).status_code, 200)

    def test_setup_can_join_existing_company(self):
        world = ErpWorld()
        self.client.post(reverse("company_setup"), {"action": "join", "company": world.company.pk})
        self.superuser.refresh_from_db()
        self.assertEqual(self.superuser.profile.company, world.company)

    def test_create_company_command_links_existing_superuser(self):
        from django.core.management import call_command

        call_command("create_company", name="Siwak-e-Tahoor", admin_username="boss", stdout=open(os.devnull, "w"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_normal_user_cannot_use_setup(self):
        from django.contrib.auth import get_user_model

        get_user_model().objects.create_user("clerk", password="pass-12345")
        self.client.login(username="clerk", password="pass-12345")
        self.assertEqual(self.client.get(reverse("company_setup")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 403)


class TenantIsolationTests(TestCase):
    """A user must never see or reference another company's data."""

    def setUp(self):
        self.a = ErpWorld("Company A", "user_a")
        self.b = ErpWorld("Company B", "user_b")
        self.order_a = SalesOrder.objects.create(company=self.a.company, customer=self.a.customer)

    def test_detail_of_other_company_is_404(self):
        self.client.login(username="user_b", password="pass-12345")
        response = self.client.get(reverse("sales_order_detail", args=[self.order_a.pk]))
        self.assertEqual(response.status_code, 404)

    def test_list_only_shows_own_company(self):
        self.client.login(username="user_b", password="pass-12345")
        response = self.client.get(reverse("customer_list"))
        names = [c.pk for c in response.context["object_list"]]
        self.assertNotIn(self.a.customer.pk, names)
        self.assertIn(self.b.customer.pk, names)

    def test_form_rejects_other_company_customer(self):
        self.client.login(username="user_b", password="pass-12345")
        response = self.client.post(reverse("sales_order_create"), {
            "customer": self.a.customer.pk, "order_date": self.b.today, "currency": "PKR",
            "source": "MANUAL", "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
            "lines-0-item": self.b.product.pk, "lines-0-quantity": "1", "lines-0-unit_price": "10",
        })
        self.assertEqual(response.status_code, 200)  # re-rendered with errors
        self.assertIn("customer", response.context["form"].errors)
        self.assertFalse(SalesOrder.objects.filter(company=self.b.company).exists())

    def test_user_without_company_is_denied(self):
        from django.contrib.auth import get_user_model

        get_user_model().objects.create_user(username="orphan", password="pass-12345")
        self.client.login(username="orphan", password="pass-12345")
        self.assertEqual(self.client.get(reverse("sales_order_list")).status_code, 403)

    def test_role_without_permission_is_denied(self):
        sales = ErpWorld("Company C", "sales_user", role="Sales")
        self.client.login(username="sales_user", password="pass-12345")
        self.assertEqual(self.client.get(reverse("expense_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales_order_list")).status_code, 200)
        self.assertIsNotNone(sales)
