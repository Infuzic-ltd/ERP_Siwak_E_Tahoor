from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.SalesOrderListView.as_view(), name="sales_order_list"),
    path("orders/new/", views.SalesOrderFormView.as_view(), name="sales_order_create"),
    path("orders/<int:pk>/", views.SalesOrderDetailView.as_view(), name="sales_order_detail"),
    path("orders/<int:pk>/edit/", views.SalesOrderUpdateView.as_view(), name="sales_order_edit"),
    path("orders/<int:pk>/print/", views.SalesOrderPrintView.as_view(), name="sales_order_print"),
    path("orders/<int:pk>/confirm/", views.ConfirmOrderView.as_view(), name="sales_order_confirm"),
    path("orders/<int:pk>/hold/", views.HoldOrderView.as_view(), name="sales_order_hold"),
    path("orders/<int:pk>/release/", views.ReleaseOrderView.as_view(), name="sales_order_release"),
    path("orders/<int:pk>/cancel/", views.CancelOrderView.as_view(), name="sales_order_cancel"),
    path("orders/<int:pk>/dispatch/", views.DispatchOrderView.as_view(), name="sales_order_dispatch"),
    path("orders/<int:pk>/shortage-po/", views.CreateShortagePOView.as_view(), name="sales_order_shortage_po"),
    path("deliveries/<int:pk>/", views.DeliveryDetailView.as_view(), name="delivery_detail"),
    path("invoices/", views.InvoiceListView.as_view(), name="invoice_list"),
    path("invoices/<int:pk>/", views.InvoiceDetailView.as_view(), name="invoice_detail"),
]
