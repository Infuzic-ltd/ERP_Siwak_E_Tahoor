from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from logistics.views import PublicTrackingView
from notifications.views import WhatsAppWebhookView
from reports.views import DashboardView

admin.site.site_header = "Siwak-e-Tahoor Solution ERP"
admin.site.site_title = "Siwak-e-Tahoor ERP Admin"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "accounts/password/",
        auth_views.PasswordChangeView.as_view(success_url="/"),
        name="password_change",
    ),
    # Public endpoints (no login): shipment tracking link and WhatsApp webhook.
    path("track/<uuid:token>/", PublicTrackingView.as_view(), name="public_tracking"),
    path("integrations/whatsapp/webhook/", WhatsAppWebhookView.as_view(), name="whatsapp_webhook"),
    path("", DashboardView.as_view(), name="dashboard"),
    path("", include("core.urls")),
    path("partners/", include("partners.urls")),
    path("inventory/", include("inventory.urls")),
    path("production/", include("production.urls")),
    path("sales/", include("sales.urls")),
    path("purchasing/", include("purchasing.urls")),
    path("logistics/", include("logistics.urls")),
    path("finance/", include("finance.urls")),
    path("notifications/", include("notifications.urls")),
    path("reports/", include("reports.urls")),
]

if settings.DEBUG:
    # In production the web server (nginx/IIS) serves MEDIA_ROOT directly.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
