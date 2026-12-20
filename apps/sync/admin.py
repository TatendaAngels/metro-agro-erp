from django.contrib import admin
from .models import Device, SyncBatch, SyncItem


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("device_uuid", "name", "branch", "user", "last_seen")
    search_fields = ("device_uuid", "name")


class SyncItemInline(admin.TabularInline):
    model = SyncItem
    extra = 0
    readonly_fields = (
        "client_transaction_uuid", "entity_type", "status",
        "message", "sale", "created_at",
    )


@admin.register(SyncBatch)
class SyncBatchAdmin(admin.ModelAdmin):
    list_display = (
        "id", "device", "user", "branch", "status",
        "items_total", "items_applied", "items_duplicate", "items_failed",
        "started_at",
    )
    list_filter = ("status", "branch")
    inlines = [SyncItemInline]