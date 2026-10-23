"""Incoming WhatsApp Cloud API webhooks: catalog orders become draft sales orders."""
import hashlib
import hmac
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction

from core.currency import BASE_CURRENCY, CURRENCY_CODES
from core.models import Company

from . import events

logger = logging.getLogger(__name__)


def signature_is_valid(body, signature_header):
    """Verify Meta's X-Hub-Signature-256 so nobody can post fake orders."""
    if not settings.WHATSAPP_APP_SECRET or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))


def _decimal(value, default="0"):
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)


@transaction.atomic
def create_order_from_catalog_message(company, message, contact_names):
    """Create a DRAFT sales order from a WhatsApp catalog 'order' message (idempotent)."""
    from inventory.models import Item
    from partners.models import Customer
    from sales.models import OrderSource, SalesOrder, SalesOrderLine
    from sales.services import recalculate_total

    message_id = message.get("id", "")
    if message_id and SalesOrder.objects.filter(company=company, external_id=message_id).exists():
        return None  # Meta retries webhooks; never create the same order twice.

    wa_number = "".join(ch for ch in message.get("from", "") if ch.isdigit())
    product_items = (message.get("order") or {}).get("product_items") or []
    if not wa_number or not product_items:
        return None

    customer = Customer.objects.filter(company=company, whatsapp=wa_number).first()
    if customer is None:
        customer = Customer.objects.create(
            company=company,
            name=contact_names.get(wa_number) or f"WhatsApp {wa_number}",
            whatsapp=wa_number,
            phone=wa_number,
            notes="Auto-created from WhatsApp catalog order.",
        )

    currency = product_items[0].get("currency", BASE_CURRENCY)
    currency = currency if currency in CURRENCY_CODES else BASE_CURRENCY
    skus = [str(p.get("product_retailer_id", "")) for p in product_items]
    items = {item.sku: item for item in Item.objects.filter(company=company, sku__in=skus, is_active=True)}
    unknown = [sku for sku in skus if sku not in items]

    order = SalesOrder.objects.create(
        company=company,
        customer=customer,
        currency=currency,
        source=OrderSource.WHATSAPP,
        external_id=message_id,
        notes=(message.get("order") or {}).get("text", "")
        + (f"\nUnknown catalog SKUs: {', '.join(unknown)}" if unknown else ""),
    )
    quantities = {}
    for product in product_items:
        item = items.get(str(product.get("product_retailer_id", "")))
        if item is None:
            continue
        entry = quantities.setdefault(item.pk, {"item": item, "qty": Decimal("0"), "price": _decimal(product.get("item_price"))})
        entry["qty"] += _decimal(product.get("quantity"), "1")
    SalesOrderLine.objects.bulk_create(
        [SalesOrderLine(order=order, item=e["item"], quantity=e["qty"], unit_price=e["price"]) for e in quantities.values()]
    )
    recalculate_total(order)
    events.order_received(order)
    return order


def process_webhook(payload):
    created = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            phone_number_id = (value.get("metadata") or {}).get("phone_number_id")
            if not phone_number_id:
                continue
            company = Company.objects.filter(whatsapp_phone_number_id=phone_number_id, is_active=True).first()
            if company is None:
                logger.info("WhatsApp webhook for unknown phone number id %s", phone_number_id)
                continue
            names = {
                contact.get("wa_id"): (contact.get("profile") or {}).get("name")
                for contact in value.get("contacts", [])
            }
            for message in value.get("messages", []):
                if message.get("type") == "order":
                    order = create_order_from_catalog_message(company, message, names)
                    if order:
                        created.append(order)
    return created
