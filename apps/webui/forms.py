from django import forms
from django.forms import modelform_factory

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