from decimal import Decimal

from django.test import TestCase

from core.exceptions import BusinessRuleError
from core.testing import ErpWorld
from core.utils import add_months
from inventory.models import StockBalance
from inventory.services import available_qty
from production.models import ProductionStatus
from production.services import complete_production, create_production_order, production_capacity


class ProductionTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()

    def test_capacity_matches_mockup(self):
        capacity = production_capacity(self.w.company, self.w.bom)
        per_component = {row["component"].name: row["max_units"] for row in capacity["rows"]}
        self.assertEqual(per_component, {"Miswak Stick": 2490, "Wrapper": 2360, "Packaging Box": 2150,
                                         "Thank You Card": 2800})
        self.assertEqual(capacity["max_units"], 2150)
        self.assertEqual(capacity["bottleneck"], self.w.box)

    def test_complete_production_consumes_and_creates_batch(self):
        order = create_production_order(company=self.w.company, product=self.w.product, quantity=100,
                                        warehouse=self.w.warehouse, user=self.w.user)
        order = complete_production(order, self.w.user)
        self.assertEqual(order.status, ProductionStatus.COMPLETED)
        self.assertEqual(available_qty(self.w.company, self.w.stick), Decimal("11950"))
        self.assertEqual(available_qty(self.w.company, self.w.product), Decimal("100"))
        # 5×500 + 5×150 + 1000 + 100 = 4,350 PKR per box
        self.assertEqual(order.total_cost, Decimal("435000.00"))
        self.assertEqual(order.batch.expiry_date, add_months(order.batch.mfg_date, 6))
        self.w.product.refresh_from_db()
        self.assertEqual(self.w.product.avg_cost, Decimal("4350.0000"))

    def test_shortage_rolls_back_everything(self):
        order = create_production_order(company=self.w.company, product=self.w.product, quantity=2200,
                                        warehouse=self.w.warehouse, user=self.w.user)
        with self.assertRaises(BusinessRuleError):
            complete_production(order, self.w.user)
        order.refresh_from_db()
        self.assertEqual(order.status, ProductionStatus.DRAFT)
        self.assertEqual(available_qty(self.w.company, self.w.stick), Decimal("12450"))
        self.assertFalse(StockBalance.objects.filter(item=self.w.product).exists())
