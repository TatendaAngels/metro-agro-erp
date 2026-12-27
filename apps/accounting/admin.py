from django.contrib import admin
from django.contrib import messages
from .models import Account, Expense, JournalEntry, JournalLine
from .services import post_expense


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "account_type", "parent", "is_active")
    list_filter = ("account_type", "is_active")
    search_fields = ("code", "name")


class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 1
    readonly_fields = ("entry",)


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ("entry_number", "date", "description", "reference_type", "status")
    list_filter = ("status", "reference_type", "branch")
    search_fields = ("entry_number", "description", "reference_id")
    inlines = [JournalLineInline]
    readonly_fields = ("entry_number", "posted_at", "reversal_of")

    def has_change_permission(self, request, obj=None):
        # Posted entries are immutable
        if obj and obj.status == JournalEntry.STATUS_POSTED:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("date", "description", "amount", "branch", "account", "paid_from")
    list_filter = ("branch", "account")
    search_fields = ("description", "reference")
    actions = ["post_to_ledger"]

    @admin.action(description="Post selected expenses to ledger")
    def post_to_ledger(self, request, queryset):
        from apps.core.models import BusinessSettings
        settings_obj = BusinessSettings.get_solo()
        count = 0
        for exp in queryset:
            if exp.journal_entry_id is None:
                je, error = post_expense(exp, settings_obj, user=request.user)
                if je:
                    exp.journal_entry = je
                    exp.save(update_fields=["journal_entry"])
                    count += 1
                elif error:
                    self.message_user(request, error, level=messages.ERROR)
        self.message_user(request, f"Posted {count} expense(s) to ledger.")