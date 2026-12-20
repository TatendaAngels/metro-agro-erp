"""
Phase 6 — Customer Management.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Customer(models.Model):
    TYPE_WALKIN = "walkin"
    TYPE_RETAIL = "retail"
    TYPE_WHOLESALE = "wholesale"
    TYPE_CREDIT = "credit"
    TYPE_CHOICES = [
        (TYPE_WALKIN, "Walk-in"),
        (TYPE_RETAIL, "Retail"),
        (TYPE_WHOLESALE, "Wholesale"),
        (TYPE_CREDIT, "Credit customer"),
    ]

    name = models.CharField(max_length=200)
    customer_type = models.CharField(
        max_length=20, choices=TYPE_CHOICES, default=TYPE_RETAIL
    )
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    credit_limit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    payment_terms_days = models.PositiveIntegerField(default=0)
    opening_balance = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    branch = models.ForeignKey(
        "core.Branch", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="customers",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["phone"]),
            models.Index(fields=["name"]),
        ]

    def __str__(self):
        return self.name


class CustomerPayment(models.Model):
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="payments"
    )
    amount = models.DecimalField(
        max_digits=18, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    method = models.CharField(max_length=30, default="cash")
    reference = models.CharField(max_length=80, blank=True)
    payment_date = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="customer_payments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date"]

    def __str__(self):
        return f"Payment {self.amount} from {self.customer.name}"