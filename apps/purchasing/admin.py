from django.contrib import admin

from .models import (
    GoodsReceivedNote,
    GoodsReceivedNoteLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    PurchaseReturnLine,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierPayment,
    SupplierPaymentAllocation,
)
from .services import receive_grn


class PurchaseOrderLineInline(admin.TabularInline):
    model = PurchaseOrderLine
    extra = 1


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("po_number", "supplier", "branch", "status", "expected_date", "created_at")
    list_filter = ("status", "branch")
    search_fields = ("po_number", "supplier__name")
    inlines = [PurchaseOrderLineInline]


class GoodsReceivedNoteLineInline(admin.TabularInline):
    model = GoodsReceivedNoteLine
    extra = 1


@admin.register(GoodsReceivedNote)
class GoodsReceivedNoteAdmin(admin.ModelAdmin):
    list_display = ("grn_number", "supplier", "branch", "warehouse", "received_date", "stock_applied")
    list_filter = ("stock_applied", "branch", "warehouse")
    search_fields = ("grn_number", "supplier__name")
    inlines = [GoodsReceivedNoteLineInline]
    actions = ["apply_stock"]

    @admin.action(description="Apply stock for selected GRNs")
    def apply_stock(self, request, queryset):
        applied = 0
        for grn in queryset:
            if not grn.stock_applied:
                receive_grn(grn, user=request.user)
                applied += 1
        self.message_user(request, f"Stock applied for {applied} GRN(s).")


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "contact_person", "phone", "email", "is_active")
    search_fields = ("name", "phone", "email", "tax_number")


class SupplierInvoiceLineInline(admin.TabularInline):
    model = SupplierInvoiceLine
    extra = 0


@admin.register(SupplierInvoice)
class SupplierInvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "supplier", "invoice_date", "total", "paid_amount", "status")
    list_filter = ("status", "supplier")
    search_fields = ("invoice_number", "supplier__name")
    inlines = [SupplierInvoiceLineInline]


class SupplierPaymentAllocationInline(admin.TabularInline):
    model = SupplierPaymentAllocation
    extra = 0


@admin.register(SupplierPayment)
class SupplierPaymentAdmin(admin.ModelAdmin):
    list_display = ("supplier", "amount", "method", "payment_date", "reference")
    list_filter = ("method", "supplier")
    search_fields = ("supplier__name", "reference")
    inlines = [SupplierPaymentAllocationInline]


class PurchaseReturnLineInline(admin.TabularInline):
    model = PurchaseReturnLine
    extra = 1


@admin.register(PurchaseReturn)
class PurchaseReturnAdmin(admin.ModelAdmin):
    list_display = ("return_number", "supplier", "branch", "return_date", "total")
    list_filter = ("branch", "supplier")
    search_fields = ("return_number", "supplier__name")
    inlines = [PurchaseReturnLineInline]
