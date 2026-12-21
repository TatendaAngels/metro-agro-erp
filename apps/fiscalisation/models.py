"""
Phase 10 — ZIMRA Fiscalisation Integration Layer.

Nothing here hardcodes ZIMRA endpoints, certificates, or rules.
All device credentials and fiscal data are entered via the interface.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class FiscalDevice(models.Model):
    STATUS_INACTIVE = "inactive"
    STATUS_ACTIVE = "active"
    STATUS_ERROR = "error"
    STATUS_CHOICES = [
        (STATUS_INACTIVE, "Inactive"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_ERROR, "Error"),
    ]

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="fiscal_devices"
    )
    name = models.CharField(max_length=120, blank=True)
    device_serial = models.CharField(max_length=120, unique=True)
    device_id = models.CharField(max_length=120, blank=True)
    certificate_path = models.CharField(
        max_length=255, blank=True,
        help_text="Local path or secret-manager key for the fiscal certificate. "
                  "Never stored in the database as plaintext.",
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_INACTIVE
    )
    last_fiscal_day_number = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["branch__name", "device_serial"]

    def __str__(self):
        return f"{self.device_serial} ({self.branch.code})"


class FiscalDay(models.Model):
    STATUS_OPEN = "open"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Open"),
        (STATUS_CLOSED, "Closed"),
    ]

    device = models.ForeignKey(
        FiscalDevice, on_delete=models.PROTECT, related_name="fiscal_days"
    )
    fiscal_day_number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN
    )
    opened_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)
    counters_json = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-fiscal_day_number"]
        unique_together = [("device", "fiscal_day_number")]

    def __str__(self):
        return f"Day {self.fiscal_day_number} — {self.device.device_serial}"


class FiscalReceipt(models.Model):
    STATUS_PENDING = "pending"
    STATUS_SUBMITTED = "submitted"
    STATUS_FISCALISED = "fiscalised"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_SUBMITTED, "Submitted"),
        (STATUS_FISCALISED, "Fiscalised"),
        (STATUS_FAILED, "Failed"),
    ]

    sale = models.OneToOneField(
        "sales.Sale", on_delete=models.PROTECT, related_name="fiscal_receipt"
    )
    device = models.ForeignKey(
        FiscalDevice, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="receipts",
    )
    fiscal_day = models.ForeignKey(
        FiscalDay, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="receipts",
    )
    fiscal_invoice_number = models.CharField(max_length=120, blank=True)
    fiscal_signature = models.TextField(blank=True)
    qr_data = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    error_message = models.TextField(blank=True)
    retry_count = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    fiscalised_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.sale.sale_number} -> {self.status}"


class FiscalCreditNote(models.Model):
    STATUS_PENDING = "pending"
    STATUS_SUBMITTED = "submitted"
    STATUS_ACCEPTED = "accepted"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_SUBMITTED, "Submitted"),
        (STATUS_ACCEPTED, "Accepted"),
        (STATUS_FAILED, "Failed"),
    ]

    sale_return = models.OneToOneField(
        "sales.SaleReturn", on_delete=models.PROTECT, related_name="fiscal_credit_note"
    )
    device = models.ForeignKey(
        FiscalDevice, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="credit_notes",
    )
    note_number = models.CharField(max_length=120, blank=True)
    signature = models.TextField(blank=True)
    qr_data = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    error_message = models.TextField(blank=True)
    retry_count = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.sale_return.return_number} -> {self.status}"


class FiscalDebitNote(models.Model):
    STATUS_PENDING = "pending"
    STATUS_SUBMITTED = "submitted"
    STATUS_ACCEPTED = "accepted"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_SUBMITTED, "Submitted"),
        (STATUS_ACCEPTED, "Accepted"),
        (STATUS_FAILED, "Failed"),
    ]

    reference = models.CharField(max_length=80)
    device = models.ForeignKey(
        FiscalDevice, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="debit_notes",
    )
    note_number = models.CharField(max_length=120, blank=True)
    signature = models.TextField(blank=True)
    qr_data = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    error_message = models.TextField(blank=True)
    retry_count = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"DebitNote {self.reference} -> {self.status}"