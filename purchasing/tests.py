import datetime
from decimal import Decimal

from django.test import TestCase

from core.exceptions import BusinessRuleError
from core.testing import ErpWorld
from finance.services import party_balances
from inventory.models import Batch
from inventory.services import available_qty
from purchasing.models import PurchaseOrder, PurchaseOrderLine, PurchaseOrderStatus
from purchasing.services import receive_goods, recalculate_total, reorder_suggestions, send_order


class PurchasingTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()

    def make_po(self, currency="PKR"):
        order = PurchaseOrder.objects.create(company=self.w.company, supplier=self.w.supplier, currency=currency,
                                             warehouse=self.w.warehouse)
        PurchaseOrderLine.objects.create(order=order, item=self.w.stick, quantity=1000, unit_price=Decimal("2"))
        recalculate_total(order)
        return order

    def test_send_locks_rate_and_expected_date(self):
        order = send_order(self.make_po("USD"), self.w.user)
        self.assertEqual(order.status, PurchaseOrderStatus.ORDERED)
        self.assertEqual(order.exchange_rate, Decimal("278.4500"))
        self.assertEqual(order.expected_date, order.order_date + datetime.timedelta(days=7))

    def test_receive_values_stock_at_locked_rate_and_credits_supplier(self):
        order = send_order(self.make_po("USD"), self.w.user)
        line = order.lines.get()
        receipt = receive_goods(order, warehouse=self.w.warehouse, user=self.w.user,
                                lines=[{"line_id": line.pk, "quantity": 400, "batch_no": "PEELU-01"}])
        order.refresh_from_db()
        self.assertEqual(order.status, PurchaseOrderStatus.PARTIAL)
        self.assertEqual(receipt.total, Decimal("800.00"))
        self.w.stick.refresh_from_db()
        self.assertEqual(self.w.stick.avg_cost, Decimal("556.9000"))  # 2 USD × 278.45
        self.assertTrue(Batch.objects.filter(batch_no="PEELU-01").exists())
        self.assertEqual(available_qty(self.w.company, self.w.stick), Decimal("400"))
        self.assertEqual(party_balances(self.w.supplier)[0]["balance"], Decimal("800.00"))

    def test_cannot_receive_more_than_ordered_or_before_sending(self):
        draft = self.make_po()
        with self.assertRaises(BusinessRuleError):
            receive_goods(draft, warehouse=self.w.warehouse, user=self.w.user,
                          lines=[{"line_id": draft.lines.get().pk, "quantity": 1}])
        order = send_order(draft, self.w.user)
        with self.assertRaises(BusinessRuleError):
            receive_goods(order, warehouse=self.w.warehouse, user=self.w.user,
                          lines=[{"line_id": order.lines.get().pk, "quantity": 1001}])

    def test_reorder_suggestions_net_of_open_pos(self):
        self.w.wrapper.reorder_level = 500
        self.w.wrapper.reorder_qty = 1000
        self.w.wrapper.save()
        self.w.stock(self.w.wrapper, 200)
        suggestion = {row["item"].pk: row for row in reorder_suggestions(self.w.company)}[self.w.wrapper.pk]
        self.assertEqual(suggestion["suggested"], Decimal("1000"))
        order = PurchaseOrder.objects.create(company=self.w.company, supplier=self.w.supplier)
        PurchaseOrderLine.objects.create(order=order, item=self.w.wrapper, quantity=300, unit_price=1)
        suggestion = {row["item"].pk: row for row in reorder_suggestions(self.w.company)}[self.w.wrapper.pk]
        self.assertEqual(suggestion["suggested"], Decimal("700"))
