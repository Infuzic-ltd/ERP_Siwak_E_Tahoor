import hmac
import json

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from core.mixins import ScopedListView, ScopedPermissionMixin

from . import services
from .models import NotificationLog
from .whatsapp import process_webhook, signature_is_valid


class NotificationLogView(ScopedListView):
    model = NotificationLog
    permission_required = "notifications.view_notificationlog"
    title = "WhatsApp & Email Log"
    template_name = "notifications/log_list.html"
    search_fields = ("recipient", "event", "message")
    status_field = "status"


class RetryNotificationView(ScopedPermissionMixin, View):
    permission_required = "notifications.change_notificationlog"

    def post(self, request, pk):
        log = get_object_or_404(NotificationLog, pk=pk, company=request.company)
        services.send(log)
        messages.info(request, f"Notification to {log.recipient}: {log.get_status_display()}.")
        return redirect("notification_log")


@method_decorator(csrf_exempt, name="dispatch")
class WhatsAppWebhookView(View):
    """Meta WhatsApp Cloud API webhook (public; authenticated by HMAC signature)."""

    def get(self, request):
        token = request.GET.get("hub.verify_token", "")
        if (
            request.GET.get("hub.mode") == "subscribe"
            and settings.WHATSAPP_VERIFY_TOKEN
            and hmac.compare_digest(token, settings.WHATSAPP_VERIFY_TOKEN)
        ):
            return HttpResponse(request.GET.get("hub.challenge", ""))
        return HttpResponseForbidden("Invalid verify token")

    def post(self, request):
        if not signature_is_valid(request.body, request.headers.get("X-Hub-Signature-256", "")):
            return HttpResponseForbidden("Invalid signature")
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return HttpResponseBadRequest("Invalid JSON")
        process_webhook(payload)
        return HttpResponse("OK")
