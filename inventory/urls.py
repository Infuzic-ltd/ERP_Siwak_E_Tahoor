from django.urls import path

from . import views

urlpatterns = [
    path("items/", views.ItemListView.as_view(), name="item_list"),
    path("items/new/", views.ItemCreateView.as_view(), name="item_create"),
    path("items/<int:pk>/", views.ItemDetailView.as_view(), name="item_detail"),
    path("items/<int:pk>/edit/", views.ItemUpdateView.as_view(), name="item_edit"),
    path("warehouses/", views.WarehouseListView.as_view(), name="warehouse_list"),
    path("warehouses/new/", views.WarehouseCreateView.as_view(), name="warehouse_create"),
    path("warehouses/<int:pk>/edit/", views.WarehouseUpdateView.as_view(), name="warehouse_edit"),
    path("stock/", views.StockLevelView.as_view(), name="stock_levels"),
    path("batches/", views.BatchListView.as_view(), name="batch_list"),
    path("batches/<int:pk>/", views.BatchDetailView.as_view(), name="batch_detail"),
    path("batches/<int:pk>/edit/", views.BatchUpdateView.as_view(), name="batch_edit"),
    path("batches/<int:pk>/labels/", views.BatchLabelsView.as_view(), name="batch_labels"),
    path("movements/", views.MovementListView.as_view(), name="movement_list"),
    path("adjust/", views.StockAdjustmentView.as_view(), name="stock_adjust"),
    path("transfer/", views.StockTransferView.as_view(), name="stock_transfer"),
]
