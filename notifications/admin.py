from django.contrib import admin

from .models import NotificationLog


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "channel", "event", "recipient", "status", "company")
    list_filter = ("company", "channel", "status")
    search_fields = ("recipient", "message")
