"""
Phase 6 — Sales & POS models.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Sale(models.Model):
    STATUS_COMPLETED = "completed"
    STATUS_HELD = "held"
    STATUS_CANCELLED = "cancelled"
    STATUS_REFUNDED = "refunded"
    STATUS_PARTIAL_REFUND = "partial_refund"
    STATUS_CHOICES = [
        (STATUS_COMPLETED, "Completed"),
        (STATUS_HELD, "Held"),
        (STATUS_CANCELLED, "Cancelled"),
        (STATUS_REFUNDED, "Refunded"),
        (STATUS_PARTIAL_REFUND, "Partially refunded"),
    ]

    TYPE_POS = "pos"
    TYPE_INVOICE = "invoice"
    TYPE_CREDIT = "credit"
    TYPE_CHOICES = [
        (TYPE_POS, "POS"),
        (TYPE_INVOICE, "Invoice"),
        (TYPE_CREDIT, "Credit sale"),
    ]

    sale_number = models.CharField(max_length=40, unique=True, blank=True)
    client_transaction_uuid = models.CharField(
        max_length=64, unique=True, null=True, blank=True,
        help_text="Unique ID from offline POS for idempotent sync.",
    )

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="sales"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", null=True, blank=True,
        on_delete=models.PROTECT, related_name="sales",
    )
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sales_processed",
    )
    customer = models.ForeignKey(
        "customers.Customer", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sales",
    )

    sale_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_POS)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_COMPLETED
    )

    subtotal = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    discount_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    tax_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    paid_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    change_due = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )

    currency = models.CharField(max_length=10, default="USD")
    notes = models.TextField(blank=True)

    device_id = models.CharField(max_length=80, blank=True)
    is_offline_origin = models.BooleanField(default=False)
    synced_at = models.DateTimeField(null=True, blank=True)

    fiscal_status = models.CharField(
        max_length=20, default="not_required",
        help_text="not_required / pending / submitted / failed / fiscalised",
    )

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["sale_number"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["status"]),
            models.Index(fields=["branch"]),
        ]

    def __str__(self):
        return self.sale_number or f"Sale #{self.pk}"


class SaleLine(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(
        "inventory.Product", on_delete=models.PROTECT, related_name="sale_lines"
    )
    description = models.CharField(max_length=250, blank=True)
    quantity = models.DecimalField(
        max_digits=18, decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unit_price = models.DecimalField(max_digits=18, decimal_places=2)
    discount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    tax_amount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    line_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000"),
        help_text="Cost at time of sale for COGS calculation.",
    )

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"


class SalePayment(models.Model):
    METHOD_CASH = "cash"
    METHOD_ECOCASH = "ecocash"
    METHOD_CARD = "card"
    METHOD_BANK = "bank"
    METHOD_CREDIT = "credit"
    METHOD_CHOICES = [
        (METHOD_CASH, "Cash"),
        (METHOD_ECOCASH, "EcoCash"),
        (METHOD_CARD, "Card"),
        (METHOD_BANK, "Bank transfer"),
        (METHOD_CREDIT, "Credit (on account)"),
    ]

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default=METHOD_CASH)
    amount = models.DecimalField(
        max_digits=18, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    reference = models.CharField(max_length=80, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sale_payments",
    )
    timestamp = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.method} {self.amount}"


class HeldSale(models.Model):
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.CASCADE, related_name="held_sales"
    )
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="held_sales",
    )
    label = models.CharField(max_length=80, blank=True)
    cart_json = models.JSONField()
    customer = models.ForeignKey(
        "customers.Customer", null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Held #{self.pk} ({self.label})"


class SaleReturn(models.Model):
    METHOD_REFUND = "refund"
    METHOD_CREDIT = "credit"
    METHOD_CHOICES = [
        (METHOD_REFUND, "Cash / original method"),
        (METHOD_CREDIT, "Credit to customer account"),
    ]

    return_number = models.CharField(max_length=40, unique=True, blank=True)
    original_sale = models.ForeignKey(
        Sale, on_delete=models.PROTECT, related_name="returns"
    )
    reason = models.TextField()
    refund_method = models.CharField(
        max_length=20, choices=METHOD_CHOICES, default=METHOD_REFUND
    )
    total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sale_returns",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.return_number or f"Return #{self.pk}"


class SaleReturnLine(models.Model):
    sale_return = models.ForeignKey(
        SaleReturn, on_delete=models.CASCADE, related_name="lines"
    )
    original_sale_line = models.ForeignKey(
        SaleLine, on_delete=models.PROTECT, related_name="return_lines"
    )
    quantity = models.DecimalField(
        max_digits=18, decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unit_price = models.DecimalField(max_digits=18, decimal_places=2)
    restock = models.BooleanField(default=True)
    line_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )

    def __str__(self):
        return f"Return {self.quantity} of {self.original_sale_line.product.sku}"


class CashReconciliation(models.Model):
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="cash_reconciliations"
    )
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="cash_reconciliations",
    )
    shift_start = models.DateTimeField()
    shift_end = models.DateTimeField(default=timezone.now)
    opening_float = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    expected_cash = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    counted_cash = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    variance = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Recon {self.branch.code} {self.shift_end:%Y-%m-%d}"


class Quotation(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_SENT = "sent"
    STATUS_ACCEPTED = "accepted"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_SENT, "Sent to customer"),
        (STATUS_ACCEPTED, "Accepted"),
        (STATUS_EXPIRED, "Expired"),
    ]

    quote_number = models.CharField(max_length=40, unique=True, blank=True)
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="quotations"
    )
    customer = models.ForeignKey(
        "customers.Customer", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="quotations",
    )
    valid_until = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT
    )
    subtotal = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    tax_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="quotations_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.quote_number or f"Quote #{self.pk}"


class QuotationLine(models.Model):
    quotation = models.ForeignKey(
        Quotation, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(
        "inventory.Product", on_delete=models.PROTECT
    )
    description = models.CharField(max_length=250, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_price = models.DecimalField(max_digits=18, decimal_places=2)
    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    tax_amount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    line_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"