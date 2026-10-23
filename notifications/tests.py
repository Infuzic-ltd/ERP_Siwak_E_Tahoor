import hashlib
import hmac
import json
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from core.testing import ErpWorld
from notifications.models import NotificationLog, NotificationStatus
from sales.models import OrderSource, SalesOrder

SECRET = "test-app-secret"


def catalog_payload(message_id="wamid.1", sku="FG-BOX", phone_id="PHONE-1"):
    return {
        "entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": phone_id},
            "contacts": [{"wa_id": "966500000001", "profile": {"name": "Khalid"}}],
            "messages": [{"id": message_id, "from": "966500000001", "type": "order", "order": {
                "text": "Please ship fast",
                "product_items": [{"product_retailer_id": sku, "quantity": 20, "item_price": 24, "currency": "USD"}],
            }}],
        }}]}]
    }


@override_settings(WHATSAPP_APP_SECRET=SECRET, WHATSAPP_VERIFY_TOKEN="verify-me")
class WhatsAppWebhookTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.company.whatsapp_phone_number_id = "PHONE-1"
        self.w.company.save()

    def post(self, payload, secret=SECRET):
        body = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.client.post(reverse("whatsapp_webhook"), body, content_type="application/json",
                                headers={"X-Hub-Signature-256": signature})

    def test_verification_handshake(self):
        url = reverse("whatsapp_webhook")
        ok = self.client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
        self.assertEqual(ok.content, b"42")
        bad = self.client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
        self.assertEqual(bad.status_code, 403)

    def test_bad_signature_is_rejected(self):
        self.assertEqual(self.post(catalog_payload(), secret="wrong").status_code, 403)
        self.assertFalse(SalesOrder.objects.exists())

    def test_catalog_order_creates_draft_once(self):
        self.assertEqual(self.post(catalog_payload()).status_code, 200)
        self.assertEqual(self.post(catalog_payload()).status_code, 200)  # Meta retry
        order = SalesOrder.objects.get()
        self.assertEqual(order.source, OrderSource.WHATSAPP)
        self.assertEqual(order.customer.name, "Khalid")
        self.assertEqual(order.total, Decimal("480.00"))
        self.assertEqual(order.currency, "USD")

    def test_unknown_phone_number_id_is_ignored(self):
        self.post(catalog_payload(phone_id="SOMEONE-ELSE"))
        self.assertFalse(SalesOrder.objects.exists())


@override_settings(WHATSAPP_ACCESS_TOKEN="")
class NotificationTests(TestCase):
    def test_without_api_whatsapp_is_logged_with_click_to_chat_link(self):
        from notifications.services import notify

        world = ErpWorld()
        with self.captureOnCommitCallbacks(execute=True):
            notify(world.company, "TEST", "Hello", whatsapp=["+92 300 1234567"], emails=["a@example.com"])
        whatsapp = NotificationLog.objects.get(channel="WHATSAPP")
        self.assertEqual(whatsapp.status, NotificationStatus.SKIPPED)
        self.assertTrue(whatsapp.wa_link.startswith("https://wa.me/923001234567?text=Hello"))
        self.assertEqual(NotificationLog.objects.get(channel="EMAIL").status, NotificationStatus.SENT)
