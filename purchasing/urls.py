from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.PurchaseOrderListView.as_view(), name="purchase_order_list"),
    path("orders/new/", views.PurchaseOrderFormView.as_view(), name="purchase_order_create"),
    path("orders/<int:pk>/", views.PurchaseOrderDetailView.as_view(), name="purchase_order_detail"),
    path("orders/<int:pk>/edit/", views.PurchaseOrderUpdateView.as_view(), name="purchase_order_edit"),
    path("orders/<int:pk>/print/", views.PurchaseOrderPrintView.as_view(), name="purchase_order_print"),
    path("orders/<int:pk>/send/", views.SendOrderView.as_view(), name="purchase_order_send"),
    path("orders/<int:pk>/cancel/", views.CancelPurchaseOrderView.as_view(), name="purchase_order_cancel"),
    path("orders/<int:pk>/receive/", views.ReceiveGoodsView.as_view(), name="purchase_order_receive"),
    path("receipts/", views.GoodsReceiptListView.as_view(), name="goods_receipt_list"),
    path("receipts/<int:pk>/", views.GoodsReceiptDetailView.as_view(), name="goods_receipt_detail"),
    path("reorder/", views.ReorderView.as_view(), name="reorder"),
]
