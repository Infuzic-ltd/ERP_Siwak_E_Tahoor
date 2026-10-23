from django.test import TestCase
from django.urls import reverse

from core.testing import ErpWorld
from reports.registry import REPORTS
from reports.views import csv_safe


class ReportTests(TestCase):
    def setUp(self):
        self.w = ErpWorld()
        self.w.mockup_stock()
        self.client.login(username="admin", password="pass-12345")

    def test_every_report_renders_and_exports(self):
        for report in REPORTS:
            with self.subTest(report=report.slug):
                self.assertEqual(self.client.get(reverse("report", args=[report.slug])).status_code, 200)
                csv_response = self.client.get(reverse("report", args=[report.slug]), {"export": "csv"})
                self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")

    def test_dashboard_shows_mockup_capacity(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["capacity"]["max_units"], 2150)

    def test_csv_cells_cannot_inject_formulas(self):
        self.assertEqual(csv_safe("=HYPERLINK(\"http://x\")"), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(csv_safe("Al Noor"), "Al Noor")
        self.assertEqual(csv_safe(None), "")
        self.assertEqual(csv_safe(-5), -5)
