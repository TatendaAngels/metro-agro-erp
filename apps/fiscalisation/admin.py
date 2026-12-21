from django.contrib import admin
from .models import (
    FiscalCreditNote, FiscalDay, FiscalDebitNote, FiscalDevice, FiscalReceipt,
)


@admin.register(FiscalDevice)
class FiscalDeviceAdmin(admin.ModelAdmin):
    list_display = ("device_serial", "branch", "status", "is_active", "last_fiscal_day_number")
    list_filter = ("status", "is_active", "branch")
    search_fields = ("device_serial", "device_id", "name")


@admin.register(FiscalDay)
class FiscalDayAdmin(admin.ModelAdmin):
    list_display = ("device", "fiscal_day_number", "status", "opened_at", "closed_at")
    list_filter = ("status", "device")


@admin.register(FiscalReceipt)
class FiscalReceiptAdmin(admin.ModelAdmin):
    list_display = (
        "sale", "device", "status", "fiscal_invoice_number",
        "retry_count", "submitted_at", "fiscalised_at",
    )
    list_filter = ("status", "device")
    search_fields = ("sale__sale_number", "fiscal_invoice_number")
    readonly_fields = (
        "sale", "device", "fiscal_day", "fiscal_invoice_number",
        "fiscal_signature", "qr_data", "status", "error_message",
        "retry_count", "submitted_at", "fiscalised_at", "created_at", "updated_at",
    )


@admin.register(FiscalCreditNote)
class FiscalCreditNoteAdmin(admin.ModelAdmin):
    list_display = ("sale_return", "device", "status", "note_number", "retry_count")
    list_filter = ("status",)


@admin.register(FiscalDebitNote)
class FiscalDebitNoteAdmin(admin.ModelAdmin):
    list_display = ("reference", "device", "status", "note_number", "retry_count")
    list_filter = ("status",)