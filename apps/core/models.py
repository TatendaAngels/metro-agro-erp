"""
Core domain models for Metro Agro Hardware ERP:
- BusinessSettings (singleton)
- Branch
- Warehouse
- UnitOfMeasure
- Category
- AuditLog

No business data is hardcoded here. All values are entered via
the system interface once the modules are built.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class BusinessSettings(models.Model):
    """
    Singleton row holding global business configuration.
    Access via BusinessSettings.get_solo().
    """
    business_name = models.CharField(max_length=200, default="METRO AGRO HARDWARE")
    logo = models.ImageField(upload_to="branding/", blank=True, null=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    tin = models.CharField("TIN", max_length=50, blank=True)
    vat_number = models.CharField("VAT number", max_length=50, blank=True)
    default_currency = models.CharField(max_length=10, default="USD")
    receipt_footer = models.TextField(blank=True)

    # --- Accounting mappings (configured in UI) ---
    cash_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Default cash account",
    )
    bank_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Default bank account",
    )
    accounts_receivable = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Accounts receivable (customer debts)",
    )
    accounts_payable = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Accounts payable (supplier debts)",
    )
    inventory_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Inventory asset account",
    )
    sales_income_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Sales revenue account",
    )
    cogs_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="Cost of goods sold account",
    )
    vat_output_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="VAT collected on sales",
    )
    vat_input_account = models.ForeignKey(
        "accounting.Account", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+", help_text="VAT paid on purchases",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Business Settings"
        verbose_name_plural = "Business Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.business_name


class Branch(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, unique=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    currency = models.CharField(max_length=10, default="USD")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class Warehouse(models.Model):
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="warehouses"
    )
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=20)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("branch", "code")]
        ordering = ["branch__name", "name"]

    def __str__(self):
        return f"{self.branch.code}/{self.name}"


class UnitOfMeasure(models.Model):
    name = models.CharField(max_length=60, unique=True)   # e.g. Kilogram
    code = models.CharField(max_length=10, unique=True)   # e.g. kg
    base_unit = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="derived_units",
        help_text="If this unit is a pack size of another unit, choose the base unit.",
    )
    conversion_factor = models.DecimalField(
        max_digits=18, decimal_places=6, default=1,
        help_text="How many base units are in 1 of this unit.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class Category(models.Model):
    name = models.CharField(max_length=120)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="children",
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("parent", "name")]
        ordering = ["name"]

    def __str__(self):
        return self.name if not self.parent else f"{self.parent} / {self.name}"


class AuditLog(models.Model):
    """
    Append-only audit trail of key business actions.
    """
    ACTION_CHOICES = [
        ("create", "Create"),
        ("update", "Update"),
        ("delete", "Delete"),
        ("login", "Login"),
        ("logout", "Logout"),
        ("other", "Other"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="audit_logs",
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES, default="other")
    entity_type = models.CharField(max_length=80)
    entity_id = models.CharField(max_length=80, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["timestamp"]),
        ]

    def __str__(self):
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {self.user} {self.action} {self.entity_type}"


class ReceiptSettings(models.Model):
    PAPER_80 = "80mm"
    PAPER_58 = "58mm"
    PAPER_A4 = "A4"
    PAPER_CHOICES = [
        (PAPER_80, "80mm Thermal (Default POS Printer)"),
        (PAPER_58, "58mm Small Thermal"),
        (PAPER_A4, "A4 Paper"),
    ]

    paper_size = models.CharField(
        max_length=10, choices=PAPER_CHOICES, default=PAPER_80
    )
    show_logo = models.BooleanField(default=True)
    show_business_name = models.BooleanField(default=True)
    show_address = models.BooleanField(default=True)
    show_phone = models.BooleanField(default=True)
    show_tin_vat = models.BooleanField(default=False)
    show_cashier = models.BooleanField(default=True)
    show_customer = models.BooleanField(default=True)
    show_tax_lines = models.BooleanField(default=True)
    show_payment_method = models.BooleanField(default=True)
    header_text = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Optional line printed at the top, e.g. 'Wholesale & Retail'.",
    )
    footer_text = models.CharField(
        max_length=250,
        blank=True,
        default="Thank you for shopping with us!",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return "Receipt Settings"