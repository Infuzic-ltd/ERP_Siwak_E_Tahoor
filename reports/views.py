import csv
import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from core.currency import display_currency
from core.mixins import CompanyRequiredMixin, ScopedPermissionMixin
from core.rates import latest_rate
from core.utils import add_months, parse_date
from finance.models import LedgerEntry, PaymentStatus
from inventory.services import expiring_batches, inventory_value, low_stock_items
from logistics.models import Shipment, ShipmentStatus
from production.models import BillOfMaterials
from production.services import production_capacity
from purchasing.models import PurchaseOrder, PurchaseOrderStatus
from sales.models import SalesInvoice, SalesOrder, SalesOrderStatus
from sales.services import requirement_analysis

from .pdf import render_report_pdf
from .registry import REPORTS, REPORTS_BY_SLUG

ALERT_LIMIT = 5
TREND_MONTHS = 12


class DashboardView(CompanyRequiredMixin, View):
    """Mirrors the Miswak ERP mockup: KPIs, BOM, box production capacity and order shortage."""

    def get(self, request):
        company, user = request.company, request.user
        today = timezone.localdate()
        fx = latest_rate(company, display_currency(request))
        context = {"title": "Dashboard"}

        if user.has_perm("inventory.view_item"):
            value = inventory_value(company)
            context["inventory_value"] = value
            context["inventory_value_fx"] = value / fx.rate if fx else None
            context["low_stock"] = list(low_stock_items(company)[:ALERT_LIMIT])
            context["expiring"] = list(expiring_batches(company)[:ALERT_LIMIT])

        if user.has_perm("production.view_billofmaterials"):
            boms = BillOfMaterials.objects.filter(company=company, is_active=True).select_related("product")
            bom = boms.filter(pk=request.GET.get("bom") or 0).first() or boms.first()
            context["boms"] = boms
            context["bom"] = bom
            if bom:
                context["bom_lines"] = bom.lines.select_related("component")
                context["capacity"] = production_capacity(company, bom)

        if user.has_perm("sales.view_salesorder"):
            open_orders = SalesOrder.objects.filter(
                company=company,
                status__in=[SalesOrderStatus.DRAFT, SalesOrderStatus.CONFIRMED, SalesOrderStatus.ON_HOLD,
                            SalesOrderStatus.PARTIAL],
            ).select_related("customer")
            context["on_hold_count"] = open_orders.filter(status=SalesOrderStatus.ON_HOLD).count()
            focus = open_orders.filter(pk=request.GET.get("order") or 0).first() or open_orders.first()
            context["open_orders"] = open_orders[:20]
            if focus:
                context["focus_order"] = focus
                context["analysis"] = requirement_analysis(focus)
            context["recent_orders"] = SalesOrder.objects.filter(company=company).select_related("customer")[:6]

        if user.has_perm("purchasing.view_purchaseorder"):
            open_pos = PurchaseOrder.objects.filter(
                company=company, status__in=[PurchaseOrderStatus.ORDERED, PurchaseOrderStatus.PARTIAL]
            )
            context["open_po_count"] = open_pos.count()
            context["late_pos"] = list(
                open_pos.filter(expected_date__lt=today).select_related("supplier").order_by("expected_date")[:ALERT_LIMIT]
            )

        if user.has_perm("logistics.view_shipment"):
            context["late_shipments"] = list(
                Shipment.objects.filter(company=company, eta__lt=today)
                .exclude(status__in=[ShipmentStatus.DELIVERED, ShipmentStatus.CANCELLED])
                .order_by("eta")[:ALERT_LIMIT]
            )

        if user.has_perm("core.view_financial_reports"):
            ledger = LedgerEntry.objects.filter(company=company, customer__isnull=False).aggregate(
                debit=Sum("debit_pkr"), credit=Sum("credit_pkr")
            )
            context["receivables"] = (ledger["debit"] or Decimal("0")) - (ledger["credit"] or Decimal("0"))
            context["overdue_invoices"] = (
                SalesInvoice.objects.filter(company=company, due_date__lt=today)
                .exclude(payment_status=PaymentStatus.PAID)
                .count()
            )
            month_sales = SalesInvoice.objects.filter(company=company, date__gte=today.replace(day=1)).aggregate(
                revenue=Sum("total_pkr"), cost=Sum("cost_pkr")
            )
            context["month_revenue"] = month_sales["revenue"] or Decimal("0")
            context["month_profit"] = context["month_revenue"] - (month_sales["cost"] or Decimal("0"))
            context["trend"] = self.sales_trend(company, today)
        return render(request, "reports/dashboard.html", context)

    @staticmethod
    def sales_trend(company, today):
        start = add_months(today.replace(day=1), -(TREND_MONTHS - 1))
        rows = (
            SalesInvoice.objects.filter(company=company, date__gte=start)
            .annotate(month=TruncMonth("date"))
            .values("month")
            .annotate(revenue=Sum("total_pkr"), cost=Sum("cost_pkr"))
        )
        by_month = {}
        for row in rows:
            month = row["month"].date() if isinstance(row["month"], datetime.datetime) else row["month"]
            by_month[month] = row
        labels, revenue, profit = [], [], []
        for index in range(TREND_MONTHS):
            month = add_months(start, index)
            row = by_month.get(month, {})
            labels.append(month.strftime("%b %y"))
            revenue.append(float(row.get("revenue") or 0))
            profit.append(float((row.get("revenue") or 0) - (row.get("cost") or 0)))
        return {"labels": labels, "revenue": revenue, "profit": profit}


class ReportIndexView(ScopedPermissionMixin, View):
    permission_required = "core.view_reports"

    def get(self, request):
        groups = {}
        for report in REPORTS:
            if request.user.has_perm(report.permission):
                groups.setdefault(report.group, []).append(report)
        return render(request, "reports/index.html", {"title": "Reports", "groups": groups})


class ReportView(CompanyRequiredMixin, View):
    def get(self, request, slug):
        report = REPORTS_BY_SLUG.get(slug)
        if report is None:
            raise Http404
        if not request.user.has_perm(report.permission):
            raise PermissionDenied
        today = timezone.localdate()
        start = parse_date(request.GET.get("from"), today.replace(month=1, day=1))
        end = parse_date(request.GET.get("to"), today)
        if start > end:
            start, end = end, start
        result = report.build(request.company, start, end, display_currency(request))
        export = request.GET.get("export")
        if export == "csv":
            return self.csv_response(report, result, start, end)
        if export == "pdf":
            response = HttpResponse(render_report_pdf(request.company, report, result, start, end),
                                    content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="{report.slug}_{start}_{end}.pdf"'
            return response
        template = "reports/report_print.html" if request.GET.get("format") == "print" else "reports/report.html"
        return render(
            request,
            template,
            {
                "title": report.title,
                "report": report,
                "result": result,
                "rows": [list(zip(row, result.columns)) for row in result.rows],
                "totals": list(zip(result.totals, result.columns)) if result.totals else None,
                "date_from": start,
                "date_to": end,
            },
        )

    @staticmethod
    def csv_response(report, result, start, end):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{report.slug}_{start}_{end}.csv"'
        response.write("﻿")  # BOM so Excel opens UTF-8 correctly
        writer = csv.writer(response)
        writer.writerow([column.label for column in result.columns])
        for row in result.rows:
            writer.writerow([csv_safe(value) for value in row])
        if result.totals:
            writer.writerow([csv_safe(value) for value in result.totals])
        return response


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Blank for None; neutralise text that Excel would run as a formula (e.g. a customer named '=HYPERLINK(...)')."""
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value
