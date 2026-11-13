"""Document numbering: every series (customer code, invoice no., …) in one place.

Each company may override the default format of a series (prefix, separator,
year, digits) and its next number from Settings → Document Numbering.
"""
from dataclasses import dataclass

from django.apps import apps
from django.db import transaction
from django.utils import timezone

from .models import DocumentSequence, NumberingScheme

MAX_PADDING = 10


@dataclass(frozen=True)
class DocumentType:
    key: str
    label: str
    model: str  # "app_label.Model" holding the numbers, used to skip numbers already taken
    field: str
    prefix: str
    include_year: bool = True
    padding: int = 4


# Adding a new numbered document = one line here + next_number(company, KEY) in its save().
DOCUMENT_TYPES = {
    doc.key: doc
    for doc in (
        DocumentType("CUST", "Customer code", "partners.Customer", "code", "CUST", include_year=False),
        DocumentType("SUP", "Supplier code", "partners.Supplier", "code", "SUP", include_year=False),
        DocumentType("SO", "Sales order", "sales.SalesOrder", "number", "SO"),
        DocumentType("DN", "Delivery note", "sales.DeliveryNote", "number", "DN"),
        DocumentType("INV", "Sales invoice", "sales.SalesInvoice", "number", "INV"),
        DocumentType("PO", "Purchase order", "purchasing.PurchaseOrder", "number", "PO"),
        DocumentType("GRN", "Goods receipt (GRN)", "purchasing.GoodsReceipt", "number", "GRN"),
        DocumentType("PRD", "Production order", "production.ProductionOrder", "number", "PRD"),
        DocumentType("BATCH", "Batch number", "inventory.Batch", "batch_no", "BT"),
        DocumentType("ADJ", "Stock adjustment", "inventory.StockMovement", "reference", "ADJ"),
        DocumentType("TRF", "Stock transfer", "inventory.StockMovement", "reference", "TRF"),
        DocumentType("RCV", "Customer receipt", "finance.Payment", "number", "RCV"),
        DocumentType("PAY", "Supplier payment", "finance.Payment", "number", "PAY"),
        DocumentType("EXP", "Expense", "finance.Expense", "number", "EXP"),
        DocumentType("SHP", "Shipment", "logistics.Shipment", "number", "SHP"),
    )
}


@dataclass(frozen=True)
class Format:
    prefix: str
    separator: str
    include_year: bool
    padding: int

    def render(self, value, year):
        parts = [self.prefix] if self.prefix else []
        if self.include_year:
            parts.append(str(year))
        parts.append(f"{value:0{self.padding}d}")
        return self.separator.join(parts)


def get_format(company, key):
    doc = DOCUMENT_TYPES[key]
    scheme = NumberingScheme.objects.filter(company=company, key=key).first()
    if scheme is None:
        return Format(doc.prefix, "-", doc.include_year, doc.padding)
    return Format(scheme.prefix, scheme.separator, scheme.include_year, scheme.padding)


def period_for(fmt, on_date=None):
    """Sequence bucket: the year for yearly series, 0 for series that never reset."""
    return (on_date or timezone.localdate()).year if fmt.include_year else 0


def _is_taken(company, doc, number):
    model = apps.get_model(doc.model)
    return model.objects.filter(company=company, **{doc.field: number}).exists()


def next_number(company, key, on_date=None):
    """Return the next free number of a series, e.g. INV-2026-0001 or INV-001.

    The sequence row is locked (SELECT … FOR UPDATE) so two users saving at the
    same moment never get the same number, and a number that already exists
    (after the format or next number was changed) is skipped, never reused.
    """
    doc = DOCUMENT_TYPES[key]
    fmt = get_format(company, key)
    year = (on_date or timezone.localdate()).year
    with transaction.atomic():
        sequence, _ = DocumentSequence.objects.select_for_update().get_or_create(
            company=company, key=key, year=period_for(fmt, on_date)
        )
        while True:
            sequence.last_value += 1
            number = fmt.render(sequence.last_value, year)
            if not _is_taken(company, doc, number):
                break
        sequence.save(update_fields=["last_value"])
    return number


def preview_next(company, key, on_date=None):
    """The number the next document would get (read-only; nothing is reserved)."""
    fmt = get_format(company, key)
    sequence = DocumentSequence.objects.filter(company=company, key=key, year=period_for(fmt, on_date)).first()
    next_value = (sequence.last_value if sequence else 0) + 1
    return next_value, fmt.render(next_value, (on_date or timezone.localdate()).year)


@transaction.atomic
def save_series(company, key, *, prefix, separator, include_year, padding, next_value):
    """Store a company's format for one series and set where its counter continues."""
    if key not in DOCUMENT_TYPES:
        raise KeyError(key)
    NumberingScheme.objects.update_or_create(
        company=company, key=key,
        defaults={"prefix": prefix, "separator": separator, "include_year": include_year, "padding": padding},
    )
    fmt = Format(prefix, separator, include_year, padding)
    sequence, _ = DocumentSequence.objects.select_for_update().get_or_create(
        company=company, key=key, year=period_for(fmt)
    )
    sequence.last_value = next_value - 1
    sequence.save(update_fields=["last_value"])
