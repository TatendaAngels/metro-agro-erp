from django.urls import path
from . import views

app_name = "webui"

urlpatterns = [
    path("business-settings/", views.business_settings_2026, name="business_settings"),
    path("transfer/<int:pk>/dispatch/", views.transfer_dispatch, name="transfer_dispatch"),
    path("transfer/<int:pk>/receive/", views.transfer_receive, name="transfer_receive"),
    path("stock-count/<int:pk>/approve/", views.stock_count_approve, name="stock_count_approve"),
    path("shop/products/", views.simple_products, name="simple_products"),
    path("shop/products/add/", views.simple_product_create, name="simple_product_add"),
    path("shop/products/<int:pk>/edit/", views.simple_product_edit, name="simple_product_edit"),
    path("shop/add-stock/", views.add_stock, name="add_stock"),
    path("<str:slug>/", views.module_list, name="list"),
    path("<str:slug>/add/", views.module_create, name="create"),
    path("<str:slug>/<int:pk>/edit/", views.module_edit, name="edit"),
    path("grn/<int:pk>/receive/", views.grn_receive_action, name="grn_receive"),
]