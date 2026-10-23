from django.urls import path

from . import views

urlpatterns = [
    path("", views.NotificationLogView.as_view(), name="notification_log"),
    path("<int:pk>/retry/", views.RetryNotificationView.as_view(), name="notification_retry"),
]
