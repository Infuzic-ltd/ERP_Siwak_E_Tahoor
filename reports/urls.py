from django.urls import path

from . import views

urlpatterns = [
    path("", views.ReportIndexView.as_view(), name="report_index"),
    path("<slug:slug>/", views.ReportView.as_view(), name="report"),
]
