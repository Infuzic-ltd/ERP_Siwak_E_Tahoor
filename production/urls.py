from django.urls import path

from . import views

urlpatterns = [
    path("boms/", views.BOMListView.as_view(), name="bom_list"),
    path("boms/new/", views.BOMCreateView.as_view(), name="bom_create"),
    path("boms/<int:pk>/", views.BOMDetailView.as_view(), name="bom_detail"),
    path("boms/<int:pk>/edit/", views.BOMUpdateView.as_view(), name="bom_edit"),
    path("orders/", views.ProductionOrderListView.as_view(), name="production_order_list"),
    path("orders/new/", views.ProductionOrderCreateView.as_view(), name="production_order_create"),
    path("orders/<int:pk>/", views.ProductionOrderDetailView.as_view(), name="production_order_detail"),
    path("orders/<int:pk>/edit/", views.ProductionOrderUpdateView.as_view(), name="production_order_edit"),
    path("orders/<int:pk>/complete/", views.CompleteProductionView.as_view(), name="production_order_complete"),
    path("orders/<int:pk>/cancel/", views.CancelProductionView.as_view(), name="production_order_cancel"),
]
