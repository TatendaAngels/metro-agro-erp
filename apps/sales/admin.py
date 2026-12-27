from django.contrib import admin
from .models import (
    CashReconciliation, HeldSale, Sale, SaleLine,
    SalePayment, SaleReturn, SaleReturnLine,
    Quotation, QuotationLine,
)


class SaleLineInline(admin.TabularInline):
    model = SaleLine
    extra = 0
    readonly_fields = ("tax_amount", "line_total", "unit_cost")


class SalePaymentInline(admin.TabularInline):
    model = SalePayment
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = (
        "sale_number", "branch", "cashier", "customer",
        "sale_type", "status", "total", "paid_total",
        "currency", "created_at",
    )
    list_filter = ("status", "sale_type", "branch", "currency")
    search_fields = ("sale_number", "customer__name", "cashier__email")
    readonly_fields = ("sale_number", "created_at", "updated_at")
    inlines = [SaleLineInline, SalePaymentInline]


@admin.register(HeldSale)
class HeldSaleAdmin(admin.ModelAdmin):
    list_display = ("id", "branch", "cashier", "label", "customer", "created_at")
    list_filter = ("branch",)
    search_fields = ("label",)


class SaleReturnLineInline(admin.TabularInline):
    model = SaleReturnLine
    extra = 0


@admin.register(SaleReturn)
class SaleReturnAdmin(admin.ModelAdmin):
    list_display = ("return_number", "original_sale", "refund_method", "total", "processed_by", "created_at")
    list_filter = ("refund_method",)
    search_fields = ("return_number", "original_sale__sale_number")
    inlines = [SaleReturnLineInline]


@admin.register(CashReconciliation)
class CashReconciliationAdmin(admin.ModelAdmin):
    list_display = ("branch", "cashier", "shift_start", "shift_end", "expected_cash", "counted_cash", "variance")
    list_filter = ("branch",)


class QuotationLineInline(admin.TabularInline):
    model = QuotationLine
    extra = 0


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = ("quote_number", "customer", "branch", "status", "total", "valid_until", "created_at")
    list_filter = ("status", "branch")
    search_fields = ("quote_number", "customer__name")
    inlines = [QuotationLineInline]