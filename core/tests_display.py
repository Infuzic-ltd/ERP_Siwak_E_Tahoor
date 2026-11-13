"""Display currency switch and product images / placeholders."""
import io
import shutil
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.models import ExchangeRate
from core.testing import ErpWorld
from inventory.templatetags.inventory_tags import item_image


def png_upload(name="photo.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "#c8924f").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class DisplayCurrencyTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        ExchangeRate.objects.create(company=self.w.company, date=self.w.today, currency="EUR", rate=Decimal("300"))
        self.client.login(username="admin", password="pass-12345")

    def test_default_is_usd(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["fx_code"], "USD")

    def test_switching_to_eur_changes_dashboard_and_reports(self):
        self.w.mockup_stock()
        self.client.post(reverse("set_display_currency"), {"currency": "EUR", "next": "/"})
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["fx"].rate, Decimal("300"))
        self.assertEqual(response.context["inventory_value_fx"], response.context["inventory_value"] / Decimal("300"))
        self.assertContains(response, "Total Inventory Value (EUR)")
        report = self.client.get(reverse("report", args=["stock-valuation"]))
        self.assertContains(report, "Value (EUR)")

    def test_invalid_currency_and_external_redirect_are_ignored(self):
        response = self.client.post(reverse("set_display_currency"), {"currency": "XYZ", "next": "https://evil.example"})
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(self.client.get(reverse("dashboard")).context["fx_code"], "USD")

    def test_latest_rates_uses_two_queries_regardless_of_currencies(self):
        from core.rates import latest_rates

        for code, value in (("GBP", "350"), ("AED", "75"), ("SAR", "74"), ("QAR", "76")):
            ExchangeRate.objects.create(company=self.w.company, date=self.w.today, currency=code, rate=Decimal(value))
        with self.assertNumQueries(2):
            rates = latest_rates(self.w.company)
        self.assertEqual(rates["USD"].rate, Decimal("278.4500"))  # today's, not the older 275 row
        self.assertEqual(set(rates), {"USD", "EUR", "GBP", "AED", "SAR", "QAR"})

    def test_quick_form_sets_any_currency(self):
        self.client.post(reverse("exchange_rate_create"), {"currency": "AED", "date": self.w.today, "rate": "75.9"})
        self.assertTrue(ExchangeRate.objects.filter(company=self.w.company, currency="AED", rate=Decimal("75.9")).exists())


class ImageTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.w = ErpWorld()
        self.client.login(username="admin", password="pass-12345")

    def test_placeholders_until_a_photo_is_uploaded(self):
        self.assertTrue(item_image(self.w.stick).endswith("img/stick.svg"))
        self.assertTrue(item_image(self.w.product).endswith("img/miswak-box.svg"))
        self.assertTrue(item_image(self.w.card).endswith("img/card.svg"))

    def test_upload_item_photo_replaces_placeholder(self):
        with override_settings(MEDIA_ROOT=self.media):
            data = {field: str(getattr(self.w.product, field)) for field in (
                "sku", "name", "category", "unit", "standard_cost", "sale_price_pkr", "sale_price_usd",
                "reorder_level", "reorder_qty", "net_weight_kg")}
            data.update(track_batches="on", is_active="on", image=png_upload())
            response = self.client.post(reverse("item_edit", args=[self.w.product.pk]), data)
            self.assertEqual(response.status_code, 302)
            self.w.product.refresh_from_db()
            self.assertIn("items/", item_image(self.w.product))

    def test_non_image_upload_is_rejected(self):
        with override_settings(MEDIA_ROOT=self.media):
            fake = SimpleUploadedFile("logo.png", b"<svg onload=alert(1)>", content_type="image/png")
            response = self.client.post(reverse("company_settings"), {"name": "X", "country": "PK",
                                                                    "batch_expiry_months": 6, "expiry_alert_days": 30,
                                                                    "dead_stock_days": 90, "logo": fake})
            self.assertEqual(response.status_code, 200)
            self.assertIn("logo", response.context["form"].errors)
