from django.urls import path

from . import views

urlpatterns = [
    path("settings/company/", views.CompanySettingsView.as_view(), name="company_settings"),
    path("settings/users/", views.UserListView.as_view(), name="user_list"),
    path("settings/users/new/", views.UserFormView.as_view(), name="user_create"),
    path("settings/users/<int:pk>/edit/", views.UserFormView.as_view(), name="user_edit"),
    path("settings/rates/", views.ExchangeRateListView.as_view(), name="exchange_rate_list"),
    path("settings/rates/new/", views.ExchangeRateCreateView.as_view(), name="exchange_rate_create"),
    path("settings/rates/fetch/", views.FetchExchangeRatesView.as_view(), name="exchange_rate_fetch"),
]
