import uuid
from decimal import Decimal

from django import forms
from django.forms import modelform_factory
from django.contrib.auth.models import Group

from apps.accounting.models import Account, Expense
from apps.accounts.models import User
from apps.core.models import Branch, UnitOfMeasure, Warehouse
from apps.customers.models import Customer, CustomerPayment
from apps.inventory.models import Product
from apps.purchasing.models import (
    GoodsReceivedNote,
    PurchaseOrder,
    PurchaseReturn,
    Supplier,
    SupplierInvoice,
)
from apps.sales.models import CashReconciliation, Quotation, Sale

from .registry import UIModelConfig


def build_model_form(config: UIModelConfig):
    fields = list(config.form_fields)
    Meta = type("Meta", (), {
        "model": config.model,
        "fields": fields,
    })
    base_attrs = {
        "__module__": __name__,
        "Meta": Meta,
    }
    # Apply clean 2026 CSS classes to widgets
    form_cls = type(f"{config.model.__name__}2026Form", (forms.ModelForm,), base_attrs)
    form = modelform_factory(
        config.model,
        form=form_cls,
        fields=fields,
        widgets={
            "description": forms.Textarea(attrs={"rows": 3, "class": "ma-input"}),
            "address": forms.Textarea(attrs={"rows": 2, "class": "ma-input"}),
            "notes": forms.Textarea(attrs={"rows": 2, "class": "ma-input"}),
            "reason": forms.Textarea(attrs={"rows": 2, "class": "ma-input"}),
        },
    )
    # Ensure every widget gets the ma-input class
    for name, field in form.base_fields.items():
        widget = field.widget
        css = widget.attrs.get("class", "")
        if "ma-input" not in css and "ma-select" not in css:
            if isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs["class"] = (css + " ma-select").strip()
            elif isinstance(widget, forms.CheckboxInput):
                pass
            else:
                widget.attrs["class"] = (css + " ma-input").strip()
    return form


class SimpleProductForm(forms.ModelForm):
    """
    Plain-English product form for shop staff.
    - Item Code is a visible field; auto-generated if left blank.
    - Users pick the Location / Warehouse where the opening stock sits.
    - Every field has clear helper text and an example.
    """

    item_code = forms.CharField(
        label="Item Code",
        required=False,
        help_text="Your shop code for this item, e.g. SEED-01 or FERT-10. "
                  "If you leave it blank we will create one for you.",
        widget=forms.TextInput(attrs={
            "class": "ma-input",
            "placeholder": "e.g. SEED-01 (optional)",
        }),
    )

    warehouse = forms.ModelChoiceField(
        label="Where is this stock kept? (Warehouse / Location)",
        queryset=Warehouse.objects.none(),
        required=False,
        help_text="Choose the store room or shop location where the opening stock is sitting.",
        widget=forms.Select(attrs={"class": "ma-select"}),
    )

    class Meta:
        model = Product
        fields = [
            "image",
            "name",
            "category",
            "unit",
            "selling_price",
            "purchase_price",
            "stock_on_hand",
            "reorder_level",
            "description",
        ]
        labels = {
            "image": "Product Picture (optional)",
            "name": "Product Name",
            "category": "Category",
            "unit": "Unit (how you sell it)",
            "selling_price": "Selling Price (what customers pay)",
            "purchase_price": "Cost Price (what you paid per unit)",
            "stock_on_hand": "Opening Stock Quantity (how many you have now)",
            "reorder_level": "Low Stock Alert Level",
            "description": "Notes / Description (optional)",
        }
        help_texts = {
            "image": "Upload a clear photo so cashiers can recognise the item quickly. Optional.",
            "name": "Type the full product name customers know it by. Example: Maize Seed 10kg.",
            "category": "Pick the group this product belongs to. Example: Seeds, Fertilisers.",
            "unit": "How is this item sold or measured? Example: Kilogram, Bag, Piece.",
            "selling_price": "Price you charge the customer for one unit. Example: 12.50",
            "purchase_price": "Price you paid the supplier for one unit. Used to calculate profit.",
            "stock_on_hand": "How many units you have right now in the shop or store room.",
            "reorder_level": "We will warn you when stock reaches this number so you can re-order. Example: 5",
            "description": "Any extra details (size, usage, manufacturer, etc.). Optional.",
        }
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. Maize Seed 10kg"
            }),
            "category": forms.Select(attrs={"class": "ma-select"}),
            "unit": forms.Select(attrs={"class": "ma-select"}),
            "selling_price": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0", "placeholder": "0.00"
            }),
            "purchase_price": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0", "placeholder": "0.00"
            }),
            "stock_on_hand": forms.NumberInput(attrs={
                "class": "ma-input", "step": "any", "min": "0", "placeholder": "e.g. 20"
            }),
            "reorder_level": forms.NumberInput(attrs={
                "class": "ma-input", "step": "any", "min": "0", "placeholder": "e.g. 5"
            }),
            "description": forms.Textarea(attrs={
                "class": "ma-input", "rows": 2, "placeholder": "Optional notes..."
            }),
            "image": forms.ClearableFileInput(attrs={"class": "ma-input"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        branch = getattr(user, "default_branch", None) if user else None
        if branch:
            self.fields["warehouse"].queryset = branch.warehouses.filter(is_active=True)
        else:
            self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True)

        if self.instance and self.instance.pk:
            self.fields["item_code"].initial = self.instance.sku

    def clean_item_code(self):
        item_code = (self.cleaned_data.get("item_code") or "").strip()
        if item_code:
            duplicates = Product.objects.filter(sku=item_code)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError("An item with this code already exists.")
        return item_code

    def clean(self):
        cleaned = super().clean()
        opening = cleaned.get("stock_on_hand") or 0
        if opening < 0:
            self.add_error("stock_on_hand", "Opening stock cannot be negative.")
        if not self.instance.pk and opening > 0 and not cleaned.get("warehouse"):
            self.add_error(
                "warehouse",
                "Please choose where the opening stock is located so we can track it correctly.",
            )
        return cleaned

    def save(self, commit=True):
        product = super().save(commit=False)
        code = (self.cleaned_data.get("item_code") or "").strip()
        if code:
            product.sku = code
        elif not product.sku:
            product.sku = "P-" + uuid.uuid4().hex[:8].upper()
        if not product.status:
            product.status = Product.STATUS_ACTIVE
        if commit:
            product.save()
        return product


class AddStockForm(forms.Form):
    product = forms.ModelChoiceField(
        label="Which product are you adding stock for?",
        queryset=Product.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="Pick the item you received or bought.",
    )
    warehouse = forms.ModelChoiceField(
        label="Where is this stock being kept?",
        queryset=Warehouse.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="Choose the shop or store room where the goods are placed.",
    )
    quantity = forms.DecimalField(
        label="Quantity Received",
        min_value=0.001,
        decimal_places=3,
        widget=forms.NumberInput(attrs={
            "class": "ma-input", "step": "any", "placeholder": "e.g. 10"
        }),
        help_text="How many units did you receive? Example: 10 bags.",
    )
    unit_cost = forms.DecimalField(
        label="Cost Price per Unit (what you paid)",
        min_value=0,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(attrs={
            "class": "ma-input", "step": "0.01", "placeholder": "e.g. 8.00"
        }),
        help_text="Used for profit calculations. You can leave it as 0 if you forgot.",
    )
    batch_number = forms.CharField(
        label="Batch / Lot Number (if printed on the package)",
        required=False,
        widget=forms.TextInput(attrs={"class": "ma-input", "placeholder": "Optional"}),
        help_text="Only needed for products that track batches (seeds, chemicals, feeds).",
    )
    expiry_date = forms.DateField(
        label="Expiry Date (if printed on the package)",
        required=False,
        widget=forms.DateInput(attrs={"class": "ma-input", "type": "date"}),
        help_text="Only needed if the product expires.",
    )
    reason = forms.CharField(
        label="Note / Reason (optional)",
        required=False,
        widget=forms.TextInput(attrs={
            "class": "ma-input",
            "placeholder": "e.g. Delivery from supplier, stock correction",
        }),
    )

    def __init__(self, *args, user=None, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        branch = getattr(user, "default_branch", None) if user else None
        self.fields["product"].queryset = Product.objects.filter(
            status=Product.STATUS_ACTIVE
        ).order_by("name")
        if branch:
            warehouse_queryset = branch.warehouses.filter(is_active=True)
        else:
            warehouse_queryset = Warehouse.objects.filter(is_active=True)
        self.fields["warehouse"].queryset = warehouse_queryset
        if product:
            self.fields["product"].initial = product.pk
        if warehouse_queryset.count() == 1:
            self.fields["warehouse"].initial = warehouse_queryset.first().pk

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        if product and product.track_batch and not cleaned.get("batch_number"):
            self.add_error(
                "batch_number",
                "A batch or lot number is required for this product.",
            )
        if (
            product
            and product.track_batch
            and product.track_expiry
            and not cleaned.get("expiry_date")
        ):
            self.add_error(
                "expiry_date",
                "An expiry date is required for this product.",
            )
        return cleaned


class UnitForm(forms.ModelForm):
    class Meta:
        model = UnitOfMeasure
        fields = ["name", "code", "base_unit", "conversion_factor", "is_active"]
        labels = {
            "name": "Unit Name",
            "code": "Short Code",
            "base_unit": "Is this a pack of another unit? (optional)",
            "conversion_factor": "How many of the base unit are in 1 of this?",
            "is_active": "Active",
        }
        help_texts = {
            "name": "Example: Kilogram, Bag, Piece, Litre.",
            "code": "Short label used on receipts. Example: kg, bag, pc, L.",
            "base_unit": "Only pick if this is a pack. Example: a Box is 12 Pieces.",
            "conversion_factor": "Usually 1. Example: Box = 12 Pieces → type 12.",
        }
        widgets = {
            "name": forms.TextInput(attrs={"class": "ma-input"}),
            "code": forms.TextInput(attrs={"class": "ma-input"}),
            "base_unit": forms.Select(attrs={"class": "ma-select"}),
            "conversion_factor": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.000001", "min": "1"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["base_unit"].queryset = UnitOfMeasure.objects.filter(is_active=True)
        self.fields["base_unit"].required = False
        self.fields["conversion_factor"].required = False
        if not self.instance.pk:
            self.fields["conversion_factor"].initial = 1

    def clean(self):
        cleaned = super().clean()
        base = cleaned.get("base_unit")
        factor = cleaned.get("conversion_factor") or 1
        if not base:
            cleaned["conversion_factor"] = 1
        elif factor <= 1:
            self.add_error(
                "conversion_factor",
                "If this is a pack, the factor must be greater than 1. Example: 12.",
            )
        return cleaned


class RemoveStockForm(forms.Form):
    REASON_CHOICES = [
        ("damage", "Damaged"),
        ("expiry", "Expired"),
        ("correction", "Stock Correction"),
        ("other", "Other"),
    ]

    product = forms.ModelChoiceField(
        label="Which product are you removing?",
        queryset=Product.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    warehouse = forms.ModelChoiceField(
        label="Where is the stock kept?",
        queryset=Warehouse.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    quantity = forms.DecimalField(
        label="Quantity to remove",
        min_value=0.001,
        decimal_places=3,
        widget=forms.NumberInput(attrs={
            "class": "ma-input", "step": "any", "placeholder": "e.g. 2"
        }),
    )
    reason_type = forms.ChoiceField(
        label="Why are you removing this stock?",
        choices=REASON_CHOICES,
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    note = forms.CharField(
        label="Extra note (optional)",
        required=False,
        widget=forms.TextInput(attrs={
            "class": "ma-input", "placeholder": "Optional details"
        }),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        branch = getattr(user, "default_branch", None) if user else None
        self.fields["product"].queryset = Product.objects.filter(
            status=Product.STATUS_ACTIVE
        ).order_by("name")
        if branch:
            self.fields["warehouse"].queryset = branch.warehouses.filter(is_active=True)
        else:
            self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True)


class SimpleCustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = [
            "name", "customer_type", "phone", "email", "address",
            "credit_limit", "branch", "is_active",
        ]
        labels = {
            "name": "Customer Name",
            "customer_type": "Customer Type",
            "phone": "Phone Number",
            "email": "Email (optional)",
            "address": "Address (optional)",
            "credit_limit": "Credit Limit (maximum they can owe you)",
            "branch": "Branch",
            "is_active": "Active",
        }
        help_texts = {
            "name": "Full name or business name. Example: John Moyo / Moyo Farms.",
            "phone": "Mobile number used for contact. Example: 0771234567",
            "credit_limit": "Set 0 if they always pay cash. Example: 500 for $500 credit.",
            "branch": "Shop where this customer is registered.",
        }
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. John Moyo"
            }),
            "customer_type": forms.Select(attrs={"class": "ma-select"}),
            "phone": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. 0771234567"
            }),
            "email": forms.EmailInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
            "address": forms.Textarea(attrs={
                "class": "ma-input", "rows": 2, "placeholder": "Optional"
            }),
            "credit_limit": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0",
                "placeholder": "0.00",
            }),
            "branch": forms.Select(attrs={"class": "ma-select"}),
        }


class SimpleExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = [
            "date", "description", "amount", "account",
            "paid_from", "branch", "reference",
        ]
        labels = {
            "date": "Date",
            "description": "What was this expense for?",
            "amount": "Amount",
            "account": "Expense Type",
            "paid_from": "Paid From (Cash / Bank)",
            "branch": "Branch",
            "reference": "Receipt / Reference (optional)",
        }
        help_texts = {
            "description": "Example: Fuel for delivery, Rent, Electricity, Packaging.",
            "amount": "How much you paid.",
            "account": "What kind of cost is this?",
            "paid_from": "Which account was used to pay?",
        }
        widgets = {
            "date": forms.DateInput(attrs={"class": "ma-input", "type": "date"}),
            "description": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. Fuel for delivery"
            }),
            "amount": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0",
                "placeholder": "0.00",
            }),
            "account": forms.Select(attrs={"class": "ma-select"}),
            "paid_from": forms.Select(attrs={"class": "ma-select"}),
            "branch": forms.Select(attrs={"class": "ma-select"}),
            "reference": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(
            is_active=True,
            account_type=Account.TYPE_EXPENSE,
        ).order_by("name")
        self.fields["paid_from"].queryset = Account.objects.filter(
            is_active=True,
            account_type=Account.TYPE_ASSET,
        ).order_by("name")


class ReceiveGoodsForm(forms.Form):
    supplier = forms.ModelChoiceField(
        label="Supplier (optional)",
        queryset=Supplier.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="Who delivered these goods? You can leave blank for walk-in or unknown.",
    )
    purchase_order = forms.ModelChoiceField(
        label="Linked Purchase Order (optional)",
        queryset=PurchaseOrder.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="Link this receipt to a purchase order to update received quantities.",
    )
    branch = forms.ModelChoiceField(
        label="Branch",
        queryset=Branch.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    warehouse = forms.ModelChoiceField(
        label="Warehouse / Location",
        queryset=Warehouse.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="Where the goods will be kept.",
    )
    received_date = forms.DateField(
        label="Date Received",
        widget=forms.DateInput(attrs={"class": "ma-input", "type": "date"}),
    )
    notes = forms.CharField(
        label="Notes (optional)",
        required=False,
        widget=forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
    )

    def __init__(self, *args, user=None, **kwargs):
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by("name")
        purchase_orders = PurchaseOrder.objects.filter(
            status__in=[
                PurchaseOrder.STATUS_DRAFT,
                PurchaseOrder.STATUS_SENT,
                PurchaseOrder.STATUS_PARTIAL,
            ]
        ).select_related("supplier", "branch").order_by("-created_at")
        branch = getattr(user, "default_branch", None) if user else None
        if branch:
            self.fields["branch"].queryset = Branch.objects.filter(
                is_active=True, pk=branch.pk
            )
            self.fields["branch"].initial = branch.pk
            self.fields["warehouse"].queryset = Warehouse.objects.filter(
                is_active=True, branch=branch
            )
            purchase_orders = purchase_orders.filter(branch=branch)
        else:
            self.fields["branch"].queryset = Branch.objects.filter(is_active=True)
            self.fields["warehouse"].queryset = Warehouse.objects.filter(
                is_active=True
            )
        self.fields["purchase_order"].queryset = purchase_orders
        self.fields["received_date"].initial = timezone.localdate()

    def clean(self):
        cleaned_data = super().clean()
        branch = cleaned_data.get("branch")
        warehouse = cleaned_data.get("warehouse")
        supplier = cleaned_data.get("supplier")
        purchase_order = cleaned_data.get("purchase_order")
        if branch and warehouse and warehouse.branch_id != branch.pk:
            self.add_error(
                "warehouse",
                "Choose a warehouse that belongs to the selected branch.",
            )
        if purchase_order:
            if branch and purchase_order.branch_id != branch.pk:
                self.add_error(
                    "purchase_order",
                    "Choose a purchase order for the selected branch.",
                )
            if supplier and purchase_order.supplier_id != supplier.pk:
                self.add_error(
                    "purchase_order",
                    "Choose a purchase order from the selected supplier.",
                )
        return cleaned_data


class SimpleSupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            "name", "contact_person", "phone", "email", "address",
            "tax_number", "payment_terms_days", "is_active",
        ]
        labels = {
            "name": "Supplier Name",
            "contact_person": "Contact Person (optional)",
            "phone": "Phone Number",
            "email": "Email (optional)",
            "address": "Address (optional)",
            "tax_number": "Tax / VAT Number (optional)",
            "payment_terms_days": "Payment Terms (days)",
            "is_active": "Active",
        }
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. Seed Co"
            }),
            "contact_person": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
            "phone": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "e.g. 0771234567"
            }),
            "email": forms.EmailInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
            "address": forms.Textarea(attrs={
                "class": "ma-input", "rows": 2, "placeholder": "Optional"
            }),
            "tax_number": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
            "payment_terms_days": forms.NumberInput(attrs={
                "class": "ma-input", "min": "0"
            }),
        }


class SimplePurchaseOrderForm(forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["po_number", "supplier", "branch", "expected_date", "notes"]
        labels = {
            "po_number": "PO Number",
            "supplier": "Supplier",
            "branch": "Branch",
            "expected_date": "Expected Delivery Date (optional)",
            "notes": "Notes (optional)",
        }
        widgets = {
            "po_number": forms.TextInput(attrs={"class": "ma-input"}),
            "supplier": forms.Select(attrs={"class": "ma-select"}),
            "branch": forms.Select(attrs={"class": "ma-select"}),
            "expected_date": forms.DateInput(attrs={
                "class": "ma-input", "type": "date"
            }),
            "notes": forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True)
        branch = getattr(user, "default_branch", None) if user else None
        if branch:
            self.fields["branch"].initial = branch.pk


class SimpleSupplierInvoiceForm(forms.ModelForm):
    class Meta:
        model = SupplierInvoice
        fields = [
            "supplier", "grn", "invoice_number", "invoice_date", "due_date",
            "subtotal", "tax", "total",
        ]
        labels = {
            "supplier": "Supplier",
            "grn": "Linked GRN (optional)",
            "invoice_number": "Invoice Number",
            "invoice_date": "Invoice Date",
            "due_date": "Due Date (optional)",
            "subtotal": "Subtotal",
            "tax": "Tax",
            "total": "Total Amount",
        }
        widgets = {
            "supplier": forms.Select(attrs={"class": "ma-select"}),
            "grn": forms.Select(attrs={"class": "ma-select"}),
            "invoice_number": forms.TextInput(attrs={"class": "ma-input"}),
            "invoice_date": forms.DateInput(attrs={
                "class": "ma-input", "type": "date"
            }),
            "due_date": forms.DateInput(attrs={
                "class": "ma-input", "type": "date"
            }),
            "subtotal": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0"
            }),
            "tax": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0"
            }),
            "total": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["grn"].queryset = GoodsReceivedNote.objects.select_related(
            "supplier"
        ).order_by("-created_at")
        self.fields["grn"].required = False

    def clean(self):
        cleaned_data = super().clean()
        supplier = cleaned_data.get("supplier")
        grn = cleaned_data.get("grn")
        if supplier and grn and grn.supplier_id != supplier.pk:
            self.add_error(
                "grn",
                "Choose a GRN received from the selected supplier.",
            )
        return cleaned_data


class SimpleSupplierPaymentForm(forms.Form):
    supplier = forms.ModelChoiceField(
        label="Supplier",
        queryset=Supplier.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    amount = forms.DecimalField(
        label="Amount Paid",
        min_value=Decimal("0.01"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            "class": "ma-input", "step": "0.01", "min": "0.01"
        }),
    )
    method = forms.ChoiceField(
        label="Paid By",
        choices=[
            ("cash", "Cash"),
            ("bank", "Bank Transfer"),
            ("ecocash", "EcoCash"),
        ],
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    reference = forms.CharField(
        label="Receipt / Reference (optional)",
        required=False,
        max_length=80,
        widget=forms.TextInput(attrs={"class": "ma-input"}),
    )
    payment_date = forms.DateField(
        label="Payment Date",
        widget=forms.DateInput(attrs={"class": "ma-input", "type": "date"}),
    )
    notes = forms.CharField(
        label="Notes (optional)",
        required=False,
        widget=forms.TextInput(attrs={"class": "ma-input"}),
    )

    def __init__(self, *args, **kwargs):
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["payment_date"].initial = timezone.localdate()


class SimplePurchaseReturnForm(forms.ModelForm):
    class Meta:
        model = PurchaseReturn
        fields = [
            "supplier", "grn", "branch", "warehouse", "return_number",
            "reason", "return_date",
        ]
        widgets = {
            "supplier": forms.Select(attrs={"class": "ma-select"}),
            "grn": forms.Select(attrs={"class": "ma-select"}),
            "branch": forms.Select(attrs={"class": "ma-select"}),
            "warehouse": forms.Select(attrs={"class": "ma-select"}),
            "return_number": forms.TextInput(attrs={"class": "ma-input"}),
            "reason": forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
            "return_date": forms.DateInput(attrs={
                "class": "ma-input", "type": "date"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["grn"].queryset = GoodsReceivedNote.objects.order_by(
            "-created_at"
        )
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(
            is_active=True
        )
        self.fields["grn"].required = False

    def clean(self):
        cleaned_data = super().clean()
        supplier = cleaned_data.get("supplier")
        grn = cleaned_data.get("grn")
        branch = cleaned_data.get("branch")
        warehouse = cleaned_data.get("warehouse")
        if supplier and grn and grn.supplier_id != supplier.pk:
            self.add_error(
                "grn",
                "Choose a GRN received from the selected supplier.",
            )
        if branch and warehouse and warehouse.branch_id != branch.pk:
            self.add_error(
                "warehouse",
                "Choose a warehouse that belongs to the selected branch.",
            )
        return cleaned_data


class SimpleSaleReturnForm(forms.Form):
    sale = forms.ModelChoiceField(
        label="Original Sale",
        queryset=Sale.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    reason = forms.CharField(
        label="Reason for Return",
        widget=forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
    )
    refund_method = forms.ChoiceField(
        label="Refund Method",
        choices=[
            ("refund", "Cash / original payment method"),
            ("credit", "Credit to customer account"),
        ],
        widget=forms.Select(attrs={"class": "ma-select"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sale"].queryset = Sale.objects.filter(
            status__in=[
                Sale.STATUS_COMPLETED,
                Sale.STATUS_PARTIAL_REFUND,
            ]
        ).order_by("-created_at")


class SimpleQuotationForm(forms.ModelForm):
    class Meta:
        model = Quotation
        fields = ["quote_number", "branch", "customer", "valid_until", "notes"]
        widgets = {
            "quote_number": forms.TextInput(attrs={"class": "ma-input"}),
            "branch": forms.Select(attrs={"class": "ma-select"}),
            "customer": forms.Select(attrs={"class": "ma-select"}),
            "valid_until": forms.DateInput({
                "class": "ma-input",
                "type": "date",
            }),
            "notes": forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True)


class SimpleUserCreateForm(forms.ModelForm):
    role = forms.ModelChoiceField(
        label="Role",
        queryset=Group.objects.all().order_by("name"),
        widget=forms.Select(attrs={"class": "ma-select"}),
        help_text="What this person is allowed to do in the system.",
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": "ma-input"}),
    )
    password2 = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput(attrs={"class": "ma-input"}),
    )

    class Meta:
        model = User
        fields = ["email", "full_name", "phone", "default_branch", "is_active"]
        labels = {
            "email": "Email (login)",
            "full_name": "Full Name",
            "phone": "Phone",
            "default_branch": "Default Branch",
            "is_active": "Active",
        }
        widgets = {
            "email": forms.EmailInput(attrs={"class": "ma-input", "placeholder": "staff@metroagro.co.zw"}),
            "full_name": forms.TextInput(attrs={"class": "ma-input", "placeholder": "e.g. Tendai Moyo"}),
            "phone": forms.TextInput(attrs={"class": "ma-input", "placeholder": "e.g. 0771234567"}),
            "default_branch": forms.Select(attrs={"class": "ma-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["default_branch"].queryset = Branch.objects.filter(is_active=True)
        self.fields["default_branch"].required = False

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Passwords do not match.")
        elif password1 and len(password1) < 6:
            self.add_error("password1", "Password must be at least 6 characters.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
            role = self.cleaned_data.get("role")
            if role:
                user.groups.add(role)
        return user


class SimpleUserEditForm(forms.ModelForm):
    role = forms.ModelChoiceField(
        label="Role",
        queryset=Group.objects.all().order_by("name"),
        widget=forms.Select(attrs={"class": "ma-select"}),
        required=False,
    )
    new_password = forms.CharField(
        label="New Password (leave blank to keep current)",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "ma-input"}),
    )

    class Meta:
        model = User
        fields = ["email", "full_name", "phone", "default_branch", "is_active"]
        widgets = {
            "email": forms.EmailInput(attrs={"class": "ma-input"}),
            "full_name": forms.TextInput(attrs={"class": "ma-input"}),
            "phone": forms.TextInput(attrs={"class": "ma-input"}),
            "default_branch": forms.Select(attrs={"class": "ma-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["default_branch"].queryset = Branch.objects.filter(is_active=True)
        self.fields["default_branch"].required = False
        if self.instance.pk:
            self.fields["role"].initial = self.instance.groups.first()

    def save(self, commit=True):
        user = super().save(commit=False)
        new_password = self.cleaned_data.get("new_password")
        if new_password:
            user.set_password(new_password)
        if commit:
            user.save()
            role = self.cleaned_data.get("role")
            user.groups.clear()
            if role:
                user.groups.add(role)
        return user
        self.fields["customer"].queryset = Customer.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["customer"].required = False


class SimpleCashShiftForm(forms.Form):
    branch = forms.ModelChoiceField(
        label="Branch",
        queryset=Branch.objects.none(),
        widget=forms.Select(attrs={"class": "ma-select"}),
    )
    opening_float = forms.DecimalField(
        label="Opening Float (cash in drawer at start)",
        min_value=Decimal("0"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={"class": "ma-input", "step": "0.01"}),
    )
    counted_cash = forms.DecimalField(
        label="Counted Cash at End of Shift",
        min_value=Decimal("0"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={"class": "ma-input", "step": "0.01"}),
    )
    shift_start = forms.DateTimeField(
        label="Shift Start",
        widget=forms.DateTimeInput(attrs={
            "class": "ma-input",
            "type": "datetime-local",
        }),
    )
    notes = forms.CharField(
        label="Notes (optional)",
        required=False,
        widget=forms.Textarea(attrs={"class": "ma-input", "rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True)


class OpeningBalanceForm(forms.Form):
    opening_cash = forms.DecimalField(
        label="Opening Cash on Hand",
        min_value=Decimal("0"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={"class": "ma-input", "step": "0.01"}),
    )
    opening_bank = forms.DecimalField(
        label="Opening Bank / Mobile Money",
        min_value=Decimal("0"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={"class": "ma-input", "step": "0.01"}),
    )
    notes = forms.CharField(
        label="Notes (optional)",
        required=False,
        widget=forms.TextInput(attrs={
            "class": "ma-input",
            "placeholder": "e.g. Starting balances as at 01 Jan 2027",
        }),
    )


class SimpleCustomerPaymentForm(forms.ModelForm):
    method = forms.ChoiceField(
        label="Paid By",
        choices=[
            ("cash", "Cash"),
            ("ecocash", "EcoCash"),
            ("card", "Card"),
            ("bank", "Bank Transfer"),
        ],
        widget=forms.Select(attrs={"class": "ma-select"}),
    )

    class Meta:
        model = CustomerPayment
        fields = [
            "customer", "amount", "method", "reference",
            "payment_date", "notes",
        ]
        labels = {
            "customer": "Customer",
            "amount": "Amount Paid",
            "reference": "Reference / Receipt No (optional)",
            "payment_date": "Payment Date",
            "notes": "Notes (optional)",
        }
        widgets = {
            "customer": forms.Select(attrs={"class": "ma-select"}),
            "amount": forms.NumberInput(attrs={
                "class": "ma-input", "step": "0.01", "min": "0.01"
            }),
            "reference": forms.TextInput(attrs={
                "class": "ma-input", "placeholder": "Optional"
            }),
            "payment_date": forms.DateInput(attrs={
                "class": "ma-input", "type": "date"
            }),
            "notes": forms.Textarea(attrs={
                "class": "ma-input", "rows": 2, "placeholder": "Optional"
            }),
        }

    def __init__(self, *args, **kwargs):
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["payment_date"].initial = timezone.localdate()
