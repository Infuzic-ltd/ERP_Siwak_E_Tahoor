import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.exceptions import BusinessRuleError
from core.testing import ErpWorld
from finance.models import LedgerEntry
from inventory.services import available_qty
from production.models import ProductionOrder
from production.services import complete_production, create_production_order
from purchasing.models import PurchaseOrder
from sales.models import SalesOrder, SalesOrderLine, SalesOrderStatus
from sales.services import (
    confirm_order,
    create_purchase_orders_for_shortage,
    dispatch_order,
    recalculate_total,
    requirement_analysis,
)


class SalesFlowTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()

    def make_order(self, quantity, customer=None, currency="USD", price="24", order_date=None):
        order = SalesOrder.objects.create(company=self.w.company, customer=customer or self.w.customer,
                                          currency=currency, warehouse=self.w.warehouse,
                                          order_date=order_date or self.w.today)
        SalesOrderLine.objects.create(order=order, item=self.w.product, quantity=quantity, unit_price=Decimal(price))
        recalculate_total(order)
        return order

    def produce(self, quantity):
        order = create_production_order(company=self.w.company, product=self.w.product, quantity=quantity,
                                        warehouse=self.w.warehouse, user=self.w.user)
        return complete_production(order, self.w.user)

    def test_requirement_analysis_matches_mockup(self):
        self.w.mockup_stock()
        analysis = requirement_analysis(self.make_order(3000))
        rows = {row["item"].name: row for row in analysis["components"]}
        self.assertEqual(rows["Miswak Stick"]["required"], Decimal("15000"))
        self.assertEqual(rows["Miswak Stick"]["shortage"], Decimal("2550"))
        self.assertEqual(rows["Wrapper"]["shortage"], Decimal("3200"))
        self.assertEqual(rows["Packaging Box"]["shortage"], Decimal("850"))
        self.assertEqual(rows["Thank You Card"]["shortage"], Decimal("200"))
        self.assertEqual(analysis["required_total"], Decimal("13050000.00"))
        self.assertEqual(analysis["shortage_total"], Decimal("2625000.00"))

    def test_second_order_does_not_double_count_stock(self):
        self.w.mockup_stock()
        first = self.make_order(2000)
        confirm_order(first, self.w.user)  # plans production that reserves components
        analysis = requirement_analysis(self.make_order(400))
        rows = {row["item"].name: row for row in analysis["components"]}
        # 12,450 sticks − 10,000 reserved for the first order = 2,450 free; 400 boxes need 2,000.
        self.assertEqual(rows["Miswak Stick"]["available"], Decimal("2450"))
        self.assertEqual(rows["Packaging Box"]["shortage"], Decimal("250"))

    def test_confirm_locks_order_date_rate_and_plans_production(self):
        self.w.mockup_stock()
        order = self.make_order(3000, order_date=self.w.today - datetime.timedelta(days=10))
        order, production_orders = confirm_order(order, self.w.user)
        self.assertEqual(order.status, SalesOrderStatus.CONFIRMED)
        self.assertEqual(order.exchange_rate, Decimal("275.0000"))  # rate of the order date, not today
        self.assertEqual(len(production_orders), 1)
        self.assertEqual(production_orders[0].quantity, Decimal("3000"))
        with self.assertRaises(BusinessRuleError):
            confirm_order(order, self.w.user)

    def test_credit_limit_puts_order_on_hold(self):
        self.w.customer.credit_limit = Decimal("100000")
        self.w.customer.save()
        order, _ = confirm_order(self.make_order(100), self.w.user)  # 2,400 USD ≈ 668k PKR
        self.assertEqual(order.status, SalesOrderStatus.ON_HOLD)
        self.assertIn("Credit limit", order.hold_reason)
        with self.assertRaises(BusinessRuleError):
            dispatch_order(order, warehouse=self.w.warehouse, quantities={}, user=self.w.user)

    def test_dispatch_creates_invoice_with_batch_and_ledger(self):
        self.w.mockup_stock()
        self.produce(100)
        order, _ = confirm_order(self.make_order(100), self.w.user)
        line = order.lines.get()
        delivery = dispatch_order(order, warehouse=self.w.warehouse, quantities={line.pk: 60}, user=self.w.user)
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrderStatus.PARTIAL)
        invoice = delivery.invoice
        self.assertEqual(invoice.total, Decimal("1440.00"))
        self.assertEqual(invoice.exchange_rate, Decimal("278.4500"))
        self.assertEqual(invoice.total_pkr, Decimal("400968.00"))
        self.assertEqual(invoice.cost_pkr, Decimal("261000.00"))  # 60 × 4,350
        self.assertIsNotNone(invoice.lines.get().batch)
        ledger = LedgerEntry.objects.get(reference=invoice.number)
        self.assertEqual((ledger.customer, ledger.debit), (self.w.customer, Decimal("1440.00")))

        dispatch_order(order, warehouse=self.w.warehouse, quantities={line.pk: 40}, user=self.w.user)
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrderStatus.DELIVERED)
        self.assertEqual(available_qty(self.w.company, self.w.product), Decimal("0"))

    def test_cannot_over_dispatch(self):
        self.w.mockup_stock()
        self.produce(10)
        order, _ = confirm_order(self.make_order(5), self.w.user)
        with self.assertRaises(BusinessRuleError):
            dispatch_order(order, warehouse=self.w.warehouse, quantities={order.lines.get().pk: 6}, user=self.w.user)

    def test_shortage_creates_draft_purchase_orders(self):
        self.w.mockup_stock()
        order = self.make_order(3000)
        orders, unassigned = create_purchase_orders_for_shortage(order, self.w.user)
        self.assertEqual(unassigned, [])
        self.assertEqual(len(orders), 1)  # all components share one preferred supplier
        quantities = {line.item.name: line.quantity for line in orders[0].lines.all()}
        self.assertEqual(quantities["Miswak Stick"], Decimal("2550"))
        self.assertEqual(PurchaseOrder.objects.get().sales_order, order)

    def test_cancel_cancels_planned_production(self):
        self.w.mockup_stock()
        order, production_orders = confirm_order(self.make_order(10), self.w.user)
        self.client.login(username="admin", password="pass-12345")
        self.client.post(reverse("sales_order_cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrderStatus.CANCELLED)
        self.assertEqual(ProductionOrder.objects.get().status, "CANCELLED")

    def test_order_form_creates_order_with_lines(self):
        self.client.login(username="admin", password="pass-12345")
        response = self.client.post(reverse("sales_order_create"), {
            "customer": self.w.customer.pk, "order_date": self.w.today, "currency": "USD", "source": "MANUAL",
            "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
            "lines-0-item": self.w.product.pk, "lines-0-quantity": "10", "lines-0-unit_price": "24",
        })
        order = SalesOrder.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.total, Decimal("240.00"))
        self.assertIsNone(order.exchange_rate)  # drafts take the rate only when confirmed
        order, _ = confirm_order(order, self.w.user)
        self.assertEqual(order.exchange_rate, Decimal("278.4500"))
