import datetime
from decimal import Decimal

from django.test import TestCase

from core.exceptions import BusinessRuleError
from core.models import ExchangeRate
from core.testing import ErpWorld
from finance.models import PaymentDirection, PaymentStatus
from finance.services import account_balances, ledger_statement, party_balances, record_expense, record_payment
from production.services import complete_production, create_production_order
from sales.models import SalesOrder, SalesOrderLine
from sales.services import confirm_order, dispatch_order, recalculate_total


class FinanceTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()
        production = create_production_order(company=self.w.company, product=self.w.product, quantity=100,
                                             warehouse=self.w.warehouse, user=self.w.user)
        complete_production(production, self.w.user)
        order = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer, currency="USD",
                                          warehouse=self.w.warehouse)
        SalesOrderLine.objects.create(order=order, item=self.w.product, quantity=50, unit_price=24)
        recalculate_total(order)
        confirm_order(order, self.w.user)
        delivery = dispatch_order(order, warehouse=self.w.warehouse, quantities={order.lines.get().pk: 50},
                                  user=self.w.user)
        self.invoice = delivery.invoice  # 1,200 USD @ 278.45

    def receive(self, amount, rate=None, account=None, date=None):
        return record_payment(company=self.w.company, user=self.w.user, direction=PaymentDirection.IN,
                              date=date or self.w.today, party=self.w.customer, account=account or self.w.usd_bank,
                              amount=Decimal(amount), currency="USD", exchange_rate=rate, method="BANK",
                              invoice=self.invoice)

    def test_partial_then_full_payment_with_fx_gain(self):
        first = self.receive("500", rate=Decimal("280.4500"))
        self.assertEqual(first.fx_gain_loss_pkr, Decimal("1000.00"))  # 500 × (280.45 − 278.45)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.payment_status, PaymentStatus.PARTIAL)
        self.receive("700")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.payment_status, PaymentStatus.PAID)
        self.assertEqual(party_balances(self.w.customer)[0]["balance"], Decimal("0.00"))

    def test_cannot_overpay_invoice(self):
        with self.assertRaises(BusinessRuleError):
            self.receive("1200.01")

    def test_foreign_account_only_takes_its_currency(self):
        with self.assertRaises(BusinessRuleError):
            record_expense(company=self.w.company, user=self.w.user, date=self.w.today, category="OTHER",
                           description="x", account=self.w.usd_bank, amount=100, currency="PKR")

    def test_usd_receipt_into_pkr_account_is_converted(self):
        self.receive("100", account=self.w.bank)
        balances = {a.name: a.balance for a in account_balances(self.w.company)}
        self.assertEqual(balances["Bank PKR"], Decimal("27845.00"))
        self.assertEqual(balances["Bank USD"], Decimal("0"))

    def test_rate_defaults_to_payment_date(self):
        ExchangeRate.objects.create(company=self.w.company, date=self.w.today - datetime.timedelta(days=3),
                                    currency="USD", rate=Decimal("276"))
        payment = self.receive("100", date=self.w.today - datetime.timedelta(days=2))
        self.assertEqual(payment.exchange_rate, Decimal("276"))

    def test_statement_running_balance(self):
        self.receive("200")
        statement = ledger_statement(self.w.customer, "USD")
        balances = [row["balance"] for row in statement["rows"]]
        self.assertEqual(balances, [Decimal("1200.00"), Decimal("1000.00")])
        self.assertEqual(statement["closing"], Decimal("1000.00"))
