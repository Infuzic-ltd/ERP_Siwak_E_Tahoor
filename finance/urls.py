from django.urls import path

from . import views

urlpatterns = [
    path("accounts/", views.CashAccountListView.as_view(), name="cash_account_list"),
    path("accounts/new/", views.CashAccountCreateView.as_view(), name="cash_account_create"),
    path("accounts/<int:pk>/edit/", views.CashAccountUpdateView.as_view(), name="cash_account_edit"),
    path("payments/", views.PaymentListView.as_view(), name="payment_list"),
    path("payments/new/", views.PaymentCreateView.as_view(), name="payment_create"),
    path("payments/<int:pk>/", views.PaymentDetailView.as_view(), name="payment_detail"),
    path("expenses/", views.ExpenseListView.as_view(), name="expense_list"),
    path("expenses/new/", views.ExpenseCreateView.as_view(), name="expense_create"),
    path("ledger/adjust/", views.LedgerAdjustmentView.as_view(), name="ledger_adjust"),
    path("ledger/<str:party_type>/<int:pk>/", views.LedgerView.as_view(), name="ledger"),
]
