"""Render any report (columns + rows) to a branded PDF with reportlab."""
import io

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .formatting import format_cell

BRAND_GREEN = colors.HexColor("#0f6b3a")
HEADER_FILL = colors.HexColor("#eef5f0")
GRID = colors.HexColor("#d9dedc")
WIDE_REPORT_COLUMNS = 6  # more columns than this → landscape page

TEXT = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.5, leading=9.5)
NUMBER = ParagraphStyle("num", parent=TEXT, alignment=TA_RIGHT)
HEAD = ParagraphStyle("head", parent=TEXT, fontName="Helvetica-Bold")
HEAD_NUMBER = ParagraphStyle("headnum", parent=HEAD, alignment=TA_RIGHT)
BOLD_NUMBER = ParagraphStyle("boldnum", parent=NUMBER, fontName="Helvetica-Bold")
BOLD = ParagraphStyle("bold", parent=TEXT, fontName="Helvetica-Bold")
TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=BRAND_GREEN)
SMALL = ParagraphStyle("small", fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor("#6b7280"))


def _is_numeric(col):
    return bool(col.fmt) and col.fmt != "date"


def _escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _header(company, report, start, end):
    lines = [Paragraph(_escape(company.legal_name or company.name), TITLE)]
    details = " · ".join(part for part in (company.address.replace("\n", ", "), company.phone, company.email) if part)
    if details:
        lines.append(Paragraph(_escape(details), SMALL))
    period = f"{start:%d %b %Y} – {end:%d %b %Y}" if report.uses_dates else f"As of {timezone.localdate():%d %b %Y}"
    lines += [Spacer(1, 4 * mm), Paragraph(_escape(report.title), ParagraphStyle("rt", parent=TITLE, fontSize=12)),
              Paragraph(f"{period} · Generated {timezone.localtime():%d %b %Y %H:%M}", SMALL), Spacer(1, 4 * mm)]
    if company.logo:
        try:
            logo = Image(company.logo.path, width=16 * mm, height=16 * mm, kind="proportional")
            return [Table([[logo, lines]], colWidths=[20 * mm, None], style=[("VALIGN", (0, 0), (-1, -1), "TOP")])]
        except (OSError, ValueError):
            pass  # missing/unreadable logo file must never break a report
    return lines


def render_report_pdf(company, report, result, start, end):
    columns = result.columns
    pagesize = landscape(A4) if len(columns) > WIDE_REPORT_COLUMNS else A4
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=pagesize, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm, title=report.title, author=company.name)

    data = [[Paragraph(_escape(c.label), HEAD_NUMBER if _is_numeric(c) else HEAD) for c in columns]]
    for row in result.rows:
        data.append([Paragraph(_escape(format_cell(v, c)), NUMBER if _is_numeric(c) else TEXT)
                     for v, c in zip(row, columns)])
    if result.totals:
        data.append([Paragraph(_escape(format_cell(v, c)), BOLD_NUMBER if _is_numeric(c) else BOLD)
                     for v, c in zip(result.totals, columns)])
    if len(data) == 1:
        data.append([Paragraph("No data for this period.", TEXT)] + [""] * (len(columns) - 1))

    style = [
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_FILL),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, BRAND_GREEN),
        ("GRID", (0, 0), (-1, -1), 0.25, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if result.totals:
        style.append(("BACKGROUND", (0, -1), (-1, -1), HEADER_FILL))
    table = Table(data, repeatRows=1, colWidths=[(doc.width / len(columns))] * len(columns))
    table.setStyle(TableStyle(style))

    story = _header(company, report, start, end) + [table]
    if result.note:
        story += [Spacer(1, 3 * mm), Paragraph(_escape(result.note), SMALL)]

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#6b7280"))
        canvas.drawString(12 * mm, 8 * mm, f"{company.name} · {report.title}")
        canvas.drawRightString(pagesize[0] - 12 * mm, 8 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
