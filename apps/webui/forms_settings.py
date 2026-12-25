from django import forms

from apps.accounting.models import Account
from apps.core.models import BusinessSettings, ReceiptSettings


class BusinessSettings2026Form(forms.ModelForm):
    class Meta:
        model = BusinessSettings
        fields = [
            "business_name", "logo", "address", "phone", "email",
            "tin", "vat_number", "default_currency", "receipt_footer",
            "cash_account", "bank_account", "accounts_receivable",
            "accounts_payable", "inventory_account", "sales_income_account",
            "cogs_account", "vat_output_account", "vat_input_account",
        ]
        widgets = {
            "business_name": forms.TextInput(attrs={"class": "ma-input"}),
            "address": forms.Textarea(attrs={"rows": 2, "class": "ma-input"}),
            "phone": forms.TextInput(attrs={"class": "ma-input"}),
            "email": forms.EmailInput(attrs={"class": "ma-input"}),
            "tin": forms.TextInput(attrs={"class": "ma-input"}),
            "vat_number": forms.TextInput(attrs={"class": "ma-input"}),
            "default_currency": forms.TextInput(attrs={"class": "ma-input"}),
            "receipt_footer": forms.Textarea(attrs={"rows": 2, "class": "ma-input"}),
            "logo": forms.ClearableFileInput(attrs={"class": "ma-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Filter accounting dropdowns to active accounts, grouped by type for clarity
        active_accounts = Account.objects.filter(is_active=True).order_by("code")
        for field_name in [
            "cash_account", "bank_account", "accounts_receivable",
            "accounts_payable", "inventory_account", "sales_income_account",
            "cogs_account", "vat_output_account", "vat_input_account",
        ]:
            self.fields[field_name].queryset = active_accounts
            self.fields[field_name].widget.attrs["class"] = "ma-select"
            self.fields[field_name].required = False


class ReceiptSettingsForm(forms.ModelForm):
    class Meta:
        model = ReceiptSettings
        fields = [
            "paper_size",
            "show_logo",
            "show_business_name",
            "show_address",
            "show_phone",
            "show_tin_vat",
            "show_cashier",
            "show_customer",
            "show_tax_lines",
            "show_payment_method",
            "header_text",
            "footer_text",
        ]
        widgets = {
            "paper_size": forms.Select(attrs={"class": "ma-select"}),
            "header_text": forms.TextInput(attrs={"class": "ma-input"}),
            "footer_text": forms.TextInput(attrs={"class": "ma-input"}),
        }