"""
Phase 5 — Purchasing & Supplier Management.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Supplier(models.Model):
    name = models.CharField(max_length=200, unique=True)
    contact_person = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tax_number = models.CharField("Tax / VAT number", max_length=60, blank=True)
    payment_terms_days = models.PositiveIntegerField(default=0)
    opening_balance = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PurchaseOrder(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_SENT = "sent"
    STATUS_PARTIAL = "partial"
    STATUS_RECEIVED = "received"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_SENT, "Sent to supplier"),
        (STATUS_PARTIAL, "Partially received"),
        (STATUS_RECEIVED, "Fully received"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    po_number = models.CharField(max_length=40, unique=True)
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="purchase_orders"
    )
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="purchase_orders"
    )
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="purchase_orders_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.po_number} — {self.supplier.name}"


class PurchaseOrderLine(models.Model):
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(
        "inventory.Product", on_delete=models.PROTECT
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    quantity_received = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal("0.000")
    )

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"


class GoodsReceivedNote(models.Model):
    grn_number = models.CharField(max_length=40, unique=True)
    purchase_order = models.ForeignKey(
        PurchaseOrder, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="grns",
    )
    supplier = models.ForeignKey(
        Supplier, null=True, blank=True,
        on_delete=models.PROTECT, related_name="grns",
    )
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="grns"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="grns"
    )
    received_date = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="grns_received",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    stock_applied = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        supplier_name = self.supplier.name if self.supplier_id else "Unknown supplier"
        return f"{self.grn_number} — {supplier_name}"


class GoodsReceivedNoteLine(models.Model):
    grn = models.ForeignKey(
        GoodsReceivedNote, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    batch_number = models.CharField(max_length=80, blank=True)
    lot_number = models.CharField(max_length=80, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    purchase_order_line = models.ForeignKey(
        PurchaseOrderLine, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="grn_lines",
    )

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"


class SupplierInvoice(models.Model):
    STATUS_UNPAID = "unpaid"
    STATUS_PARTIAL = "partial"
    STATUS_PAID = "paid"
    STATUS_CHOICES = [
        (STATUS_UNPAID, "Unpaid"),
        (STATUS_PARTIAL, "Partially paid"),
        (STATUS_PAID, "Paid"),
    ]

    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="invoices"
    )
    grn = models.ForeignKey(
        GoodsReceivedNote, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="invoices",
    )
    invoice_number = models.CharField(max_length=60)
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    tax = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    paid_amount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_UNPAID
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-invoice_date"]
        unique_together = [("supplier", "invoice_number")]

    @property
    def balance(self) -> Decimal:
        return self.total - self.paid_amount

    def __str__(self):
        return f"{self.invoice_number} — {self.supplier.name}"


class SupplierInvoiceLine(models.Model):
    invoice = models.ForeignKey(
        SupplierInvoice, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT
    )
    description = models.CharField(max_length=250, blank=True)
    quantity = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal("1")
    )
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0")
    )
    line_total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )

    def save(self, *args, **kwargs):
        self.line_total = (
            (self.quantity or Decimal("0"))
            * (self.unit_cost or Decimal("0"))
        )
        super().save(*args, **kwargs)

    def __str__(self):
        label = self.description or (
            self.product.sku if self.product else "Line"
        )
        return f"{label} x {self.quantity}"


class SupplierPayment(models.Model):
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="payments"
    )
    amount = models.DecimalField(
        max_digits=18, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    method = models.CharField(max_length=30, default="cash")
    reference = models.CharField(max_length=80, blank=True)
    payment_date = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="supplier_payments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date"]

    def __str__(self):
        return f"Payment {self.amount} to {self.supplier.name}"


class SupplierPaymentAllocation(models.Model):
    payment = models.ForeignKey(
        SupplierPayment, on_delete=models.CASCADE, related_name="allocations"
    )
    invoice = models.ForeignKey(
        SupplierInvoice, on_delete=models.PROTECT, related_name="allocations"
    )
    amount = models.DecimalField(
        max_digits=18, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    def __str__(self):
        return f"{self.amount} -> {self.invoice.invoice_number}"


class PurchaseReturn(models.Model):
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="purchase_returns"
    )
    grn = models.ForeignKey(
        GoodsReceivedNote, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="returns",
    )
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="purchase_returns"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="purchase_returns"
    )
    return_number = models.CharField(max_length=40, unique=True)
    reason = models.TextField()
    return_date = models.DateField(default=timezone.localdate)
    total = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="purchase_returns_processed",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.return_number} — {self.supplier.name}"


class PurchaseReturnLine(models.Model):
    purchase_return = models.ForeignKey(
        PurchaseReturn, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    batch_number = models.CharField(max_length=80, blank=True)

    @property
    def line_total(self) -> Decimal:
        return self.quantity * self.unit_cost

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"