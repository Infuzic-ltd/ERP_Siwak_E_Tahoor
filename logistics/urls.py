from django.urls import path

from . import views

urlpatterns = [
    path("shipments/", views.ShipmentListView.as_view(), name="shipment_list"),
    path("shipments/new/", views.ShipmentCreateView.as_view(), name="shipment_create"),
    path("shipments/<int:pk>/", views.ShipmentDetailView.as_view(), name="shipment_detail"),
    path("shipments/<int:pk>/edit/", views.ShipmentUpdateView.as_view(), name="shipment_edit"),
    path("shipments/<int:pk>/status/", views.ShipmentStatusView.as_view(), name="shipment_status"),
]
