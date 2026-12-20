from django.conf import settings
from django.db import models


class Device(models.Model):
    device_uuid = models.CharField(max_length=80, unique=True)
    branch = models.ForeignKey(
        "core.Branch", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="devices",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="devices",
    )
    name = models.CharField(max_length=120, blank=True)
    platform = models.CharField(max_length=80, blank=True)
    app_version = models.CharField(max_length=40, blank=True)
    last_seen = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name or self.device_uuid


class SyncBatch(models.Model):
    STATUS_SUCCESS = "success"
    STATUS_PARTIAL = "partial"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_SUCCESS, "Success"),
        (STATUS_PARTIAL, "Partial"),
        (STATUS_FAILED, "Failed"),
    ]

    device = models.ForeignKey(
        Device, null=True, blank=True, on_delete=models.SET_NULL, related_name="batches"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sync_batches",
    )
    branch = models.ForeignKey(
        "core.Branch", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sync_batches",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_SUCCESS)
    items_total = models.PositiveIntegerField(default=0)
    items_applied = models.PositiveIntegerField(default=0)
    items_duplicate = models.PositiveIntegerField(default=0)
    items_failed = models.PositiveIntegerField(default=0)
    error_log = models.TextField(blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Batch #{self.pk} ({self.status})"


class SyncItem(models.Model):
    STATUS_APPLIED = "applied"
    STATUS_DUPLICATE = "duplicate"
    STATUS_REJECTED = "rejected"
    STATUS_CONFLICT = "conflict"
    STATUS_CHOICES = [
        (STATUS_APPLIED, "Applied"),
        (STATUS_DUPLICATE, "Duplicate (already synced)"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_CONFLICT, "Conflict"),
    ]

    batch = models.ForeignKey(
        SyncBatch, on_delete=models.CASCADE, related_name="items"
    )
    client_transaction_uuid = models.CharField(max_length=64, db_index=True)
    entity_type = models.CharField(max_length=40, default="sale")
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    message = models.TextField(blank=True)
    sale = models.ForeignKey(
        "sales.Sale", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="sync_items",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.client_transaction_uuid} -> {self.status}"