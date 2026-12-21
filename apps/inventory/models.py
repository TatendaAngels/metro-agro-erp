"""
Phase 4 — Inventory & Stock Management for Metro Agro Hardware ERP.

Entities:
- Product              : catalog item with pricing, units, tax, reorder level
- StockBatch           : batch/lot with optional expiry and unit cost
- StockMovement        : immutable stock ledger entry
- StockAdjustment      : authorised stock count/adjustment record

All stock changes go through services.py (never edit stock directly).
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Product(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_INACTIVE = "inactive"
    STATUS_DISCONTINUED = "discontinued"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_INACTIVE, "Inactive"),
        (STATUS_DISCONTINUED, "Discontinued"),
    ]

    name = models.CharField(max_length=200)
    sku = models.CharField("SKU", max_length=60, unique=True)
    barcode = models.CharField(max_length=80, unique=True, null=True, blank=True)
    image = models.ImageField(upload_to="products/", blank=True, null=True)
    description = models.TextField(blank=True)

    category = models.ForeignKey(
        "core.Category", on_delete=models.PROTECT, related_name="products"
    )
    brand = models.CharField(max_length=120, blank=True)
    unit = models.ForeignKey(
        "core.UnitOfMeasure", on_delete=models.PROTECT, related_name="products"
    )

    purchase_price = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    selling_price = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    wholesale_price = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    min_selling_price = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    reorder_level = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    # Cached total stock across all batches (updated by inventory service)
    stock_on_hand = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal("0.000"),
    )

    track_batch = models.BooleanField(
        default=False,
        help_text="If enabled, stock must be received into batches/lots.",
    )
    track_expiry = models.BooleanField(
        default=False,
        help_text="If enabled, batches must have expiry dates and FEFO is used.",
    )

    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00"),
        help_text="Percentage, e.g. 15.00 for 15% VAT. Configurable per product.",
    )

    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["sku"]),
            models.Index(fields=["barcode"]),
            models.Index(fields=["name"]),
        ]

    @property
    def is_low_stock(self) -> bool:
        return self.stock_on_hand <= self.reorder_level and self.stock_on_hand > 0

    @property
    def is_out_of_stock(self) -> bool:
        return self.stock_on_hand <= 0

    def __str__(self):
        return f"{self.name} [{self.sku}]"


class StockBatch(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="batches"
    )
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="stock_batches"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="stock_batches"
    )
    batch_number = models.CharField(max_length=80)
    lot_number = models.CharField(max_length=80, blank=True)
    expiry_date = models.DateField(null=True, blank=True)

    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )

    quantity_received = models.DecimalField(max_digits=18, decimal_places=3)
    quantity_remaining = models.DecimalField(max_digits=18, decimal_places=3)

    received_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "received_at", "id"]
        unique_together = [("product", "branch", "warehouse", "batch_number")]
        indexes = [
            models.Index(fields=["product", "branch"]),
            models.Index(fields=["expiry_date"]),
        ]

    def __str__(self):
        return f"{self.product.sku} / {self.batch_number} @ {self.branch.code}"


class StockMovement(models.Model):
    TYPE_OPENING = "opening"
    TYPE_RECEIPT = "receipt"
    TYPE_SALE = "sale"
    TYPE_ADJUSTMENT = "adjustment"
    TYPE_TRANSFER_IN = "transfer_in"
    TYPE_TRANSFER_OUT = "transfer_out"
    TYPE_RETURN_IN = "return_in"
    TYPE_RETURN_OUT = "return_out"
    TYPE_DAMAGE = "damage"
    TYPE_EXPIRY = "expiry"

    TYPE_CHOICES = [
        (TYPE_OPENING, "Opening stock"),
        (TYPE_RECEIPT, "Stock receipt"),
        (TYPE_SALE, "Sale"),
        (TYPE_ADJUSTMENT, "Adjustment"),
        (TYPE_TRANSFER_IN, "Transfer in"),
        (TYPE_TRANSFER_OUT, "Transfer out"),
        (TYPE_RETURN_IN, "Customer return"),
        (TYPE_RETURN_OUT, "Supplier return"),
        (TYPE_DAMAGE, "Damaged stock"),
        (TYPE_EXPIRY, "Expired stock"),
    ]

    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="movements"
    )
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="stock_movements"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="stock_movements"
    )
    batch = models.ForeignKey(
        StockBatch, null=True, blank=True, on_delete=models.PROTECT,
        related_name="movements",
    )

    movement_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    quantity = models.DecimalField(
        max_digits=18, decimal_places=3,
        help_text="Signed quantity: positive = increase, negative = decrease.",
    )
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )

    reference_type = models.CharField(max_length=60, blank=True)
    reference_id = models.CharField(max_length=60, blank=True)
    reason = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["product", "branch"]),
            models.Index(fields=["movement_type"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        return f"{self.movement_type} {self.quantity} {self.product.sku}"


class StockAdjustment(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_APPROVED = "approved"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="stock_adjustments"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="stock_adjustments"
    )
    reason = models.TextField()
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_adjustments_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_adjustments_approved",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"ADJ-{self.pk} ({self.status})"


class StockAdjustmentLine(models.Model):
    adjustment = models.ForeignKey(
        StockAdjustment, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity_delta = models.DecimalField(
        max_digits=18, decimal_places=3,
        help_text="Signed quantity: positive = add, negative = remove.",
    )
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    note = models.CharField(max_length=200, blank=True)

    def __str__(self):
        return f"{self.product.sku}: {self.quantity_delta}"


class StockTransfer(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_IN_TRANSIT = "in_transit"
    STATUS_RECEIVED = "received"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_IN_TRANSIT, "In transit"),
        (STATUS_RECEIVED, "Received"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    reference = models.CharField(max_length=40, unique=True)
    from_branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="transfers_out"
    )
    from_warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="transfers_out"
    )
    to_branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="transfers_in"
    )
    to_warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="transfers_in"
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_transfers_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_transfers_approved",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} ({self.from_branch.code} → {self.to_branch.code})"


class StockTransferLine(models.Model):
    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    batch_number = models.CharField(max_length=80, blank=True)
    expiry_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.product.sku} x {self.quantity}"


class StockCount(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_APPROVED = "approved"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="stock_counts"
    )
    warehouse = models.ForeignKey(
        "core.Warehouse", on_delete=models.PROTECT, related_name="stock_counts"
    )
    count_date = models.DateField(default=timezone.localdate)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_counts_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="stock_counts_approved",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-count_date", "-id"]

    def __str__(self):
        return f"Count #{self.pk} ({self.branch.code})"


class StockCountLine(models.Model):
    stock_count = models.ForeignKey(
        StockCount, on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    system_quantity = models.DecimalField(max_digits=18, decimal_places=3)
    counted_quantity = models.DecimalField(max_digits=18, decimal_places=3)
    variance = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal("0.000")
    )
    note = models.CharField(max_length=200, blank=True)

    def save(self, *args, **kwargs):
        self.variance = (self.counted_quantity or Decimal("0")) - (self.system_quantity or Decimal("0"))
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.sku}: {self.variance}"