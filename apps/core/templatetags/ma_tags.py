from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def money(value, currency="USD"):
    if value is None:
        value = Decimal("0.00")
    try:
        val = Decimal(value)
    except Exception:
        return value
    return f"{currency} {val:,.2f}"


@register.filter
def qty(value):
    if value is None:
        value = Decimal("0")
    try:
        val = Decimal(value)
    except Exception:
        return value
    if val == val.to_integral():
        return f"{int(val):,}"
    return f"{val:,.2f}"


@register.simple_tag
def query_replace(request, **kwargs):
    """Preserve current query parameters while replacing/adding some."""
    params = request.GET.copy()
    for key, val in kwargs.items():
        if val is None or val == "":
            params.pop(key, None)
        else:
            params[key] = val
    return params.urlencode()