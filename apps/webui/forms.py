import uuid

from django import forms
from django.forms import modelform_factory

from apps.inventory.models import Product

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
    - Auto-generates SKU if left blank
    - Sensible defaults for tax, status, reorder level
    - Supports picture upload
    """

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
            "selling_price": "Selling Price",
            "purchase_price": "Cost Price (what you paid)",
            "stock_on_hand": "Opening Stock Quantity",
            "reorder_level": "Alert me when stock reaches",
            "description": "Notes / Description (optional)",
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
                "class": "ma-input", "step": "any", "min": "0", "placeholder": "0"
            }),
            "reorder_level": forms.NumberInput(attrs={
                "class": "ma-input", "step": "any", "min": "0", "placeholder": "e.g. 5"
            }),
            "description": forms.Textarea(attrs={
                "class": "ma-input", "rows": 2, "placeholder": "Optional notes..."
            }),
            "image": forms.ClearableFileInput(attrs={"class": "ma-input"}),
        }

    def save(self, commit=True):
        product = super().save(commit=False)
        if not product.sku:
            product.sku = "P-" + uuid.uuid4().hex[:8].upper()
        if product.status is None:
            product.status = Product.STATUS_ACTIVE
        if commit:
            product.save()
        return product