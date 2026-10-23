"""End-to-end flows through the real views (forms, permissions, redirects)."""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.testing import ErpWorld
from finance.models import Payment, PaymentStatus
from logistics.models import Shipment, ShipmentStatus
from notifications.models import NotificationLog
from production.models import ProductionOrder, ProductionStatus
from purchasing.models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine
from purchasing.services import recalculate_total as recalc_po
from sales.models import SalesInvoice, SalesOrder, SalesOrderStatus


class WorkflowViewTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()
        self.client.login(username="admin", password="pass-12345")

    def post(self, name, data=None, *args):
        return self.client.post(reverse(name, args=args), data or {})

    def test_order_to_cash(self):
        # Production through the UI.
        self.post("production_order_create", {"product": self.w.product.pk, "quantity": "50",
                                              "warehouse": self.w.warehouse.pk, "planned_date": self.w.today})
        production = ProductionOrder.objects.get()
        self.post("production_order_complete", None, production.pk)
        production.refresh_from_db()
        self.assertEqual(production.status, ProductionStatus.COMPLETED)

        # Sales order → confirm → dispatch.
        self.post("sales_order_create", {
            "customer": self.w.customer.pk, "order_date": self.w.today, "currency": "USD", "source": "MANUAL",
            "warehouse": self.w.warehouse.pk, "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
            "lines-0-item": self.w.product.pk, "lines-0-quantity": "50", "lines-0-unit_price": "24",
        })
        order = SalesOrder.objects.get()
        self.post("sales_order_confirm", None, order.pk)
        line = order.lines.get()
        response = self.post("sales_order_dispatch", {
            "warehouse": self.w.warehouse.pk, "date": self.w.today, "packages": "2", "gross_weight_kg": "6",
            "net_weight_kg": "0", f"qty_{line.pk}": "50",
        }, order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrderStatus.DELIVERED)
        invoice = SalesInvoice.objects.get()
        self.assertRedirects(response, reverse("delivery_detail", args=[invoice.delivery.pk]))

        # Shipment tracking with customer notification.
        self.w.customer.whatsapp = "966500000001"
        self.w.customer.save()
        self.post("shipment_create", {"direction": "EXPORT", "delivery": invoice.delivery.pk, "mode": "SEA",
                                      "customs_status": "PENDING", "freight_cost": "0", "freight_currency": "PKR",
                                      "notify_customer": "on"})
        shipment = Shipment.objects.get()
        self.assertEqual(shipment.sales_order, order)
        self.post("shipment_status", {"status": ShipmentStatus.SHIPPED, "location": "Karachi"}, shipment.pk)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, ShipmentStatus.SHIPPED)
        self.assertEqual(self.client.get(reverse("public_tracking", args=[shipment.tracking_token])).status_code, 200)
        self.assertTrue(NotificationLog.objects.filter(event="SHIPMENT_SHIPPED").exists())

        # Customer pays in full.
        self.post("payment_create", {"direction": "IN", "date": self.w.today, "customer": self.w.customer.pk,
                                     "sales_invoice": invoice.pk, "account": self.w.usd_bank.pk, "method": "BANK",
                                     "amount": "1200", "currency": "USD"})
        invoice.refresh_from_db()
        self.assertEqual(invoice.payment_status, PaymentStatus.PAID)

    def test_procure_to_pay(self):
        order = PurchaseOrder.objects.create(company=self.w.company, supplier=self.w.supplier,
                                             warehouse=self.w.warehouse)
        PurchaseOrderLine.objects.create(order=order, item=self.w.wrapper, quantity=100, unit_price=Decimal("150"))
        recalc_po(order)
        self.post("purchase_order_send", None, order.pk)
        line = order.lines.get()
        self.post("purchase_order_receive", {"warehouse": self.w.warehouse.pk, "date": self.w.today,
                                             f"qty_{line.pk}": "100"}, order.pk)
        receipt = GoodsReceipt.objects.get()
        self.post("payment_create", {"direction": "OUT", "date": self.w.today, "supplier": self.w.supplier.pk,
                                     "goods_receipt": receipt.pk, "account": self.w.bank.pk, "method": "BANK",
                                     "amount": "15000", "currency": "PKR"})
        receipt.refresh_from_db()
        self.assertEqual(receipt.payment_status, PaymentStatus.PAID)
        self.assertEqual(Payment.objects.get().supplier, self.w.supplier)

    def test_confirmed_order_cannot_be_edited(self):
        order = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer,
                                          status=SalesOrderStatus.CONFIRMED)
        response = self.client.get(reverse("sales_order_edit", args=[order.pk]))
        self.assertRedirects(response, order.get_absolute_url())

    def test_actions_require_post(self):
        order = SalesOrder.objects.create(company=self.w.company, customer=self.w.customer)
        self.assertEqual(self.client.get(reverse("sales_order_confirm", args=[order.pk])).status_code, 405)
