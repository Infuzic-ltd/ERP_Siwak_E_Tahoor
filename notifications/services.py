"""Delivery of WhatsApp/email notifications.

Messages are logged inside the business transaction and sent only after it
commits, so a rolled-back dispatch never tells a customer it shipped.
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import Channel, NotificationLog, NotificationStatus

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def _digits(phone):
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def notify(company, event, message, *, whatsapp=(), emails=(), subject=""):
    logs = []
    for number in {_digits(n) for n in whatsapp if _digits(n)}:
        logs.append(
            NotificationLog(company=company, channel=Channel.WHATSAPP, event=event, recipient=number, message=message)
        )
    for email in {e.strip() for e in emails if e and e.strip()}:
        logs.append(
            NotificationLog(
                company=company, channel=Channel.EMAIL, event=event, recipient=email,
                subject=subject or event.replace("_", " ").title(), message=message,
            )
        )
    if not logs:
        return []
    created = NotificationLog.objects.bulk_create(logs)
    ids = [log.pk for log in created]
    transaction.on_commit(lambda: send_by_ids(ids))
    return created


def send_by_ids(ids):
    for log in NotificationLog.objects.filter(pk__in=ids).select_related("company"):
        send(log)


def whatsapp_configured(company):
    return bool(settings.WHATSAPP_ACCESS_TOKEN and (company.whatsapp_phone_number_id or settings.WHATSAPP_PHONE_NUMBER_ID))


def _send_whatsapp(log):
    phone_number_id = log.company.whatsapp_phone_number_id or settings.WHATSAPP_PHONE_NUMBER_ID
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{phone_number_id}/messages"
    body = json.dumps(
        {"messaging_product": "whatsapp", "to": log.recipient, "type": "text", "text": {"body": log.message}}
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=settings.OUTBOUND_HTTP_TIMEOUT_SECONDS) as response:
        response.read()


def send(log):
    """Try to deliver one message; never raises (failures are recorded for retry)."""
    if log.status == NotificationStatus.SENT:
        return log
    log.attempts += 1
    try:
        if log.channel == Channel.WHATSAPP:
            if not whatsapp_configured(log.company):
                log.status = NotificationStatus.SKIPPED
                log.error = "WhatsApp Cloud API not configured. Use the click-to-chat link to send manually."
                log.save(update_fields=["status", "error", "attempts", "updated_at"])
                return log
            _send_whatsapp(log)
        else:
            send_mail(
                subject=log.subject,
                message=log.message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[log.recipient],
            )
    except (urllib.error.URLError, OSError, ValueError) as exc:
        logger.warning("Notification %s failed: %s", log.pk, exc)
        log.status = NotificationStatus.FAILED
        log.error = str(exc)[:500]
    else:
        log.status = NotificationStatus.SENT
        log.error = ""
        log.sent_at = timezone.now()
    log.save(update_fields=["status", "error", "attempts", "sent_at", "updated_at"])
    return log


def retry_pending(limit=200):
    pending = NotificationLog.objects.filter(
        status__in=[NotificationStatus.QUEUED, NotificationStatus.FAILED], attempts__lt=MAX_ATTEMPTS
    ).select_related("company")[:limit]
    return [send(log) for log in pending]
