from django.urls import path
from . import views

app_name = "pos"

urlpatterns = [
    path("", views.pos_terminal, name="terminal"),
    path("api/search/", views.pos_search_products, name="search"),
    path("api/checkout/", views.pos_checkout, name="checkout"),
    path("api/hold/", views.pos_hold_sale, name="hold"),
]