import datetime
from decimal import Decimal

from django.test import TestCase

from core.exceptions import BusinessRuleError
from core.testing import ErpWorld
from inventory.models import Batch, MovementType, StockBalance, Warehouse
from inventory.services import (
    allocate,
    available_qty,
    block_expired_batches,
    inventory_value,
    issue_stock,
    post_movement,
    transfer_stock,
)


class StockTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()

    def test_weighted_average_cost(self):
        self.w.stock(self.w.wrapper, 100, cost=100)
        self.w.stock(self.w.wrapper, 300, cost=200)
        self.w.wrapper.refresh_from_db()
        self.assertEqual(self.w.wrapper.avg_cost, Decimal("175.0000"))
        self.assertEqual(inventory_value(self.w.company), Decimal("70000.00"))

    def test_negative_stock_is_blocked(self):
        self.w.stock(self.w.wrapper, 10)
        with self.assertRaises(BusinessRuleError):
            post_movement(company=self.w.company, item=self.w.wrapper, warehouse=self.w.warehouse,
                          quantity=-11, movement_type=MovementType.ADJUSTMENT)
        balance = StockBalance.objects.get(item=self.w.wrapper)
        self.assertEqual(balance.quantity, Decimal("10"))

    def test_fefo_skips_expired_and_blocked_batches(self):
        today = self.w.today
        self.w.stock(self.w.stick, 50, batch_no="EXPIRED", mfg_date=today - datetime.timedelta(days=200),
                     expiry_date=today - datetime.timedelta(days=1))
        self.w.stock(self.w.stick, 50, batch_no="LATE", mfg_date=today, expiry_date=today + datetime.timedelta(days=200))
        self.w.stock(self.w.stick, 50, batch_no="SOON", mfg_date=today, expiry_date=today + datetime.timedelta(days=20))
        self.w.stock(self.w.stick, 50, batch_no="BLOCKED", mfg_date=today, expiry_date=today + datetime.timedelta(days=5))
        Batch.objects.filter(batch_no="BLOCKED").update(is_blocked=True)

        picks = allocate(self.w.company, self.w.stick, self.w.warehouse, 70)
        self.assertEqual([(b.batch_no, q) for b, q in picks], [("SOON", Decimal("50")), ("LATE", Decimal("20"))])
        self.assertEqual(available_qty(self.w.company, self.w.stick), Decimal("100"))
        with self.assertRaises(BusinessRuleError):
            allocate(self.w.company, self.w.stick, self.w.warehouse, 101)

    def test_batch_expiring_today_is_unusable(self):
        self.w.stock(self.w.stick, 10, batch_no="TODAY", mfg_date=self.w.today - datetime.timedelta(days=100),
                     expiry_date=self.w.today)
        with self.assertRaises(BusinessRuleError):
            issue_stock(company=self.w.company, item=self.w.stick, warehouse=self.w.warehouse, quantity=1,
                        movement_type=MovementType.SALES_DISPATCH, reference="T")
        self.assertEqual(block_expired_batches(self.w.company), 1)

    def test_default_expiry_is_six_months(self):
        mfg = datetime.date(2026, 1, 31)
        self.w.stock(self.w.stick, 5, mfg_date=mfg)
        self.assertEqual(Batch.objects.get(item=self.w.stick).expiry_date, datetime.date(2026, 7, 31))

    def test_transfer_keeps_batch_and_cost(self):
        store = Warehouse.objects.create(company=self.w.company, code="PORT", name="Port store")
        self.w.stock(self.w.stick, 40, cost=500)
        transfer_stock(company=self.w.company, item=self.w.stick, from_warehouse=self.w.warehouse,
                       to_warehouse=store, quantity=15, user=self.w.user)
        moved = StockBalance.objects.get(warehouse=store)
        self.assertEqual(moved.quantity, Decimal("15"))
        self.assertIsNotNone(moved.batch)
        self.assertEqual(available_qty(self.w.company, self.w.stick), Decimal("40"))

    def test_cannot_post_to_other_company_warehouse(self):
        other = ErpWorld("Other", "other")
        with self.assertRaises(BusinessRuleError):
            post_movement(company=self.w.company, item=self.w.wrapper, warehouse=other.warehouse, quantity=1,
                          movement_type=MovementType.OPENING)
