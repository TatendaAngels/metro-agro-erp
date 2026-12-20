from django.contrib import admin
from django.http import HttpResponseRedirect
from django.urls import reverse

admin.site.site_header = "METRO AGRO HARDWARE — ERP Administration"
admin.site.site_title = "Metro Agro Hardware ERP"
admin.site.index_title = "Business Control Center"
from .models import (
    AuditLog, Branch, BusinessSettings, Category, UnitOfMeasure, Warehouse,
)


@admin.register(BusinessSettings)
class BusinessSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Identity", {
            "fields": ("business_name", "logo", "address", "phone", "email")
        }),
        ("Tax & currency", {
            "fields": ("tin", "vat_number", "default_currency")
        }),
        ("Receipt", {
            "fields": ("receipt_footer",)
        }),
    )

    def has_add_permission(self, request):
        # Singleton — disable adding a second row via admin
        return not BusinessSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        return HttpResponseRedirect(reverse("webui:business_settings"))

    def change_view(self, request, object_id, form_url="", extra_context=None):
        return HttpResponseRedirect(reverse("webui:business_settings"))


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "currency", "is_active")
    list_filter = ("is_active", "currency")
    search_fields = ("name", "code")


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "branch", "is_active")
    list_filter = ("branch", "is_active")
    search_fields = ("name", "code")


@admin.register(UnitOfMeasure)
class UnitOfMeasureAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "base_unit", "conversion_factor", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "user", "action", "entity_type", "entity_id")
    list_filter = ("action", "entity_type")
    search_fields = ("entity_type", "entity_id")
    readonly_fields = (
        "user", "action", "entity_type", "entity_id",
        "before", "after", "ip_address", "timestamp",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False