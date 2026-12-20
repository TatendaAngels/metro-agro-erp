from django.contrib import admin
from .models import Customer, CustomerPayment


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = (
        "name", "customer_type", "phone", "credit_limit",
        "payment_terms_days", "branch", "is_active",
    )
    list_filter = ("customer_type", "is_active", "branch")
    search_fields = ("name", "phone", "email")


@admin.register(CustomerPayment)
class CustomerPaymentAdmin(admin.ModelAdmin):
    list_display = ("customer", "amount", "method", "payment_date", "reference")
    list_filter = ("method", "customer")
    search_fields = ("customer__name", "reference")
    