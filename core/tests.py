import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.exceptions import BusinessRuleError
from core.numbering import next_number
from core.rates import get_rate, store_rates
from core.testing import ErpWorld
from core.utils import add_months
from sales.models import SalesOrder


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
        self.assertEqual(next_number(a.company, "CUST", yearly=False), "CUST-0003")  # 2 customers in fixture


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
