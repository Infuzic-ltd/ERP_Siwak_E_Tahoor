from logistics.models import Shipment

from ..base import Col, ReportResult


def shipment_report(company, start, end, fx_code="USD"):
    shipments = (
        Shipment.objects.filter(company=company, created_at__date__range=(start, end))
        .select_related("sales_order__customer", "purchase_order__supplier")
        .order_by("created_at")
    )
    rows = [[s.number, s.get_direction_display(), str(s.party or "—"), s.get_mode_display(), s.carrier or "—",
             s.container_number or "—", s.bl_number or "—", s.etd, s.eta, s.get_customs_status_display(),
             f"{s.get_status_display()} (past ETA)" if s.is_late else s.get_status_display()] for s in shipments]
    return ReportResult(
        columns=[Col("Shipment"), Col("Direction"), Col("Party"), Col("Mode"), Col("Carrier"), Col("Container"),
                 Col("B/L / AWB"), Col("ETD", "date"), Col("ETA", "date"), Col("Customs"), Col("Status")],
        rows=rows,
    )
