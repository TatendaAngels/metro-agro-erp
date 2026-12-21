from django.urls import path
from . import views

app_name = "api_public"

urlpatterns = [
    path("business/", views.public_business_info, name="business"),
    path("products/", views.public_products, name="products"),
    path("orders/enquiry/", views.public_order_enquiry, name="order_enquiry"),
]