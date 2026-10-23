import urllib.parse

from django.db import models

from core.models import CompanyScopedModel


class Channel(models.TextChoices):
    WHATSAPP = "WHATSAPP", "WhatsApp"
    EMAIL = "EMAIL", "Email"


class NotificationStatus(models.TextChoices):
    QUEUED = "QUEUED", "Queued"
    SENT = "SENT", "Sent"
    FAILED = "FAILED", "Failed"
    SKIPPED = "SKIPPED", "Not sent (API not configured)"


class NotificationLog(CompanyScopedModel):
    """Every WhatsApp/email the ERP sends (or would send) is logged here."""

    channel = models.CharField(max_length=10, choices=Channel.choices)
    event = models.CharField(max_length=40)
    recipient = models.CharField(max_length=150)
    subject = models.CharField(max_length=200, blank=True)
    message = models.TextField()
    status = models.CharField(max_length=10, choices=NotificationStatus.choices, default=NotificationStatus.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"], name="idx_notification_status")]

    def __str__(self):
        return f"{self.get_channel_display()} → {self.recipient}: {self.event}"

    @property
    def wa_link(self):
        """Manual click-to-chat fallback when the WhatsApp Cloud API is not configured."""
        if self.channel != Channel.WHATSAPP:
            return ""
        digits = "".join(ch for ch in self.recipient if ch.isdigit())
        return f"https://wa.me/{digits}?text={urllib.parse.quote(self.message)}"
