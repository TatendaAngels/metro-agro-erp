from django.contrib import admin
from .models import (
    Product, StockAdjustment, StockAdjustmentLine, StockBatch, StockMovement,
)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "sku", "name", "category", "unit", "selling_price",
        "stock_on_hand", "reorder_level", "status", "is_low_stock",
    )
    list_filter = ("status", "category", "unit", "track_batch", "track_expiry")
    search_fields = ("name", "sku", "barcode", "brand")
    readonly_fields = ("stock_on_hand", "created_at", "updated_at")

    def is_low_stock(self, obj):
        return obj.is_low_stock
    is_low_stock.boolean = True


@admin.register(StockBatch)
class StockBatchAdmin(admin.ModelAdmin):
    list_display = (
        "product", "batch_number", "branch", "warehouse",
        "expiry_date", "quantity_received", "quantity_remaining",
    )
    list_filter = ("branch", "warehouse")
    search_fields = ("product__name", "product__sku", "batch_number", "lot_number")
    readonly_fields = ("created_at",)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "created_at", "product", "branch", "warehouse",
        "movement_type", "quantity", "unit_cost", "reference_type",
    )
    list_filter = ("movement_type", "branch", "warehouse")
    search_fields = ("product__name", "product__sku", "reference_id", "reason")
    readonly_fields = (
        "product", "branch", "warehouse", "batch",
        "movement_type", "quantity", "unit_cost",
        "reference_type", "reference_id", "reason",
        "created_by", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class StockAdjustmentLineInline(admin.TabularInline):
    model = StockAdjustmentLine
    extra = 1


@admin.register(StockAdjustment)
class StockAdjustmentAdmin(admin.ModelAdmin):
    list_display = ("id", "branch", "warehouse", "status", "created_by", "created_at")
    list_filter = ("status", "branch")
    inlines = [StockAdjustmentLineInline]