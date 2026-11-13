from django.urls import path

from . import views

urlpatterns = [
    path("setup/", views.CompanySetupView.as_view(), name="company_setup"),
    path("settings/company/", views.CompanySettingsView.as_view(), name="company_settings"),
    path("settings/numbering/", views.NumberingListView.as_view(), name="numbering_list"),
    path("settings/numbering/<str:key>/", views.NumberingEditView.as_view(), name="numbering_edit"),
    path("settings/users/", views.UserListView.as_view(), name="user_list"),
    path("settings/users/new/", views.UserFormView.as_view(), name="user_create"),
    path("settings/users/<int:pk>/edit/", views.UserFormView.as_view(), name="user_edit"),
    path("settings/rates/", views.ExchangeRateListView.as_view(), name="exchange_rate_list"),
    path("settings/rates/new/", views.ExchangeRateSetView.as_view(), name="exchange_rate_create"),
    path("settings/rates/<int:pk>/edit/", views.ExchangeRateUpdateView.as_view(), name="exchange_rate_edit"),
    path("settings/display-currency/", views.SetDisplayCurrencyView.as_view(), name="set_display_currency"),
    path("settings/rates/fetch/", views.FetchExchangeRatesView.as_view(), name="exchange_rate_fetch"),
]
