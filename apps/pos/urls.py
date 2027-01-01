from django.urls import path
from . import views

app_name = "pos"

urlpatterns = [
    path("", views.pos_terminal, name="terminal"),
    path("full/", views.pos_full, name="full"),
    path("api/catalog/", views.pos_catalog, name="catalog"),
    path("api/search/", views.pos_search_products, name="search"),
    path("api/checkout/", views.pos_checkout, name="checkout"),
    path("api/sync/", views.pos_sync, name="sync"),
    path("api/hold/", views.pos_hold_sale, name="hold"),
    path("receipt/<int:sale_id>/", views.pos_receipt, name="receipt"),
]