from django.contrib import admin
from .models import APIKey


@admin.register(APIKey)
class APIKeyAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "is_active", "created_by", "created_at", "last_used_at")
    readonly_fields = ("key", "created_at", "last_used_at")