from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.testing import ErpWorld
from production.services import complete_production, create_production_order
from purchasing.models import PurchaseOrder, PurchaseOrderLine
from purchasing.services import receive_goods, recalculate_total, send_order
from reports.definitions import inventory, purchasing, sales
from reports.registry import REPORTS
from reports.views import csv_safe
from sales.models import SalesOrder, SalesOrderLine
from sales.services import confirm_order, dispatch_order, recalculate_total as recalc_so


class ReportTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()
        self.client.login(username="admin", password="pass-12345")

    def test_every_report_renders_prints_and_exports(self):
        for report in REPORTS:
            with self.subTest(report=report.slug):
                url = reverse("report", args=[report.slug])
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertEqual(self.client.get(url, {"format": "print"}).status_code, 200)
                csv_response = self.client.get(url, {"export": "csv"})
                self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")
                pdf_response = self.client.get(url, {"export": "pdf"})
                self.assertEqual(pdf_response["Content-Type"], "application/pdf")
                self.assertTrue(pdf_response.content.startswith(b"%PDF"))

    def test_dashboard_shows_mockup_capacity(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["capacity"]["max_units"], 2150)

    def test_csv_cells_cannot_inject_formulas(self):
        self.assertEqual(csv_safe("=HYPERLINK(\"http://x\")"), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(csv_safe("Al Noor"), "Al Noor")
        self.assertEqual(csv_safe(None), "")
        self.assertEqual(csv_safe(-5), -5)

    def test_reports_never_show_another_companys_data(self):
        other = ErpWorld("Other Co", "other")
        other.mockup_stock()
        result = inventory.stock_movement_summary(self.w.company, self.w.today, self.w.today)
        self.assertEqual(len(result.rows), 4)  # only this company's four components


class ReportFigureTests(TestCase):
    """The numbers in the new reports match what actually happened."""

    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()
        production = create_production_order(company=self.w.company, product=self.w.product, quantity=100,
                                              warehouse=self.w.warehouse, user=self.w.user)
        complete_production(production, self.w.user)
        order = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer, currency="USD",
                                          warehouse=self.w.warehouse)
        SalesOrderLine.objects.create(order=order, item=self.w.product, quantity=100, unit_price=24)
        recalc_so(order)
        confirm_order(order, self.w.user)
        dispatch_order(order, warehouse=self.w.warehouse, quantities={order.lines.get().pk: 40}, user=self.w.user)
        self.today = self.w.today

    def test_sales_invoice_and_customer_balance(self):
        invoices = sales.sales_invoice_report(self.w.company, self.today, self.today)
        self.assertEqual(invoices.rows[0][6:9], [Decimal("960.00"), Decimal("0"), Decimal("960.00")])
        balances = sales.customer_balances(self.w.company, self.today, self.today)
        self.assertEqual([row[1:4] for row in balances.rows], [["Al Noor Traders", "USD", Decimal("960.00")]])

    def test_sales_order_progress_and_dispatch_traceability(self):
        orders = sales.sales_order_report(self.w.company, self.today, self.today)
        self.assertEqual(orders.rows[0][7:10], [Decimal("100"), Decimal("40"), Decimal("40")])
        dispatches = sales.dispatch_report(self.w.company, self.today, self.today)
        self.assertTrue(dispatches.rows[0][5].startswith("BT-"))

    def test_stock_movement_summary(self):
        rows = {r[1]: r for r in inventory.stock_movement_summary(self.w.company, self.today, self.today).rows}
        # 12,450 opening-stock sticks in, 500 consumed by production.
        self.assertEqual(rows["Miswak Stick"][4:7], [Decimal("12450"), Decimal("500"), Decimal("11950")])
        self.assertEqual(rows["Miswak Box"][4:7], [Decimal("100"), Decimal("40"), Decimal("60")])

    def test_purchase_order_report_and_pending_deliveries(self):
        po = PurchaseOrder.objects.create(company=self.w.company, supplier=self.w.supplier, warehouse=self.w.warehouse)
        PurchaseOrderLine.objects.create(order=po, item=self.w.wrapper, quantity=1000, unit_price=150)
        recalculate_total(po)
        send_order(po, self.w.user)
        receive_goods(po, warehouse=self.w.warehouse, user=self.w.user,
                      lines=[{"line_id": po.lines.get().pk, "quantity": 400}])
        report = purchasing.purchase_order_report(self.w.company, self.today, self.today)
        self.assertEqual(report.rows[0][7:10], [Decimal("1000"), Decimal("400"), Decimal("40")])
        pending = purchasing.pending_deliveries(self.w.company, self.today, self.today)
        self.assertEqual(pending.rows[0][5], Decimal("600"))
        self.assertEqual(purchasing.supplier_balances(self.w.company, self.today, self.today).rows[0][3],
                         Decimal("60000.00"))
