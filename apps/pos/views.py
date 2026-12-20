import json
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.customers.models import Customer
from apps.inventory.models import Product
from apps.sales.models import HeldSale, SalePayment
from apps.sales.services import create_sale


@login_required
def pos_terminal(request):
    branch = getattr(request.user, "default_branch", None)
    products = Product.objects.filter(status=Product.STATUS_ACTIVE).select_related("category", "unit")
    customers = Customer.objects.filter(is_active=True)
    held = HeldSale.objects.filter(branch=branch) if branch else HeldSale.objects.none()
    return render(request, "pos/terminal.html", {
        "products": products,
        "customers": customers,
        "held_sales": held,
        "payment_methods": SalePayment.METHOD_CHOICES,
    })


@login_required
def pos_search_products(request):
    q = (request.GET.get("q") or "").strip()
    qs = Product.objects.filter(status=Product.STATUS_ACTIVE)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q))
    qs = qs[:30]
    data = [{
        "id": p.pk,
        "name": p.name,
        "sku": p.sku,
        "barcode": p.barcode or "",
        "price": str(p.selling_price),
        "tax_rate": str(p.tax_rate),
        "stock": str(p.stock_on_hand),
        "category": p.category.name,
        "unit": p.unit.code,
        "image": p.image.url if p.image else "",
    } for p in qs]
    return JsonResponse({"results": data})


@login_required
@require_POST
def pos_checkout(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    branch = getattr(request.user, "default_branch", None)
    if not branch:
        return JsonResponse({"ok": False, "error": "Your user has no default branch configured."}, status=400)

    warehouse = branch.warehouses.filter(is_active=True).first()
    if not warehouse:
        return JsonResponse({"ok": False, "error": "No active warehouse configured for this branch."}, status=400)

    items_in = payload.get("items") or []
    payments_in = payload.get("payments") or []
    customer_id = payload.get("customer_id")

    if not items_in:
        return JsonResponse({"ok": False, "error": "Cart is empty."}, status=400)

    try:
        resolved_items = []
        for row in items_in:
            product = Product.objects.get(pk=row["product_id"])
            resolved_items.append({
                "product": product,
                "quantity": Decimal(str(row["quantity"])),
                "unit_price": Decimal(str(row.get("unit_price", product.selling_price))),
                "discount": Decimal(str(row.get("discount", "0"))),
                "tax_rate": Decimal(str(row.get("tax_rate", product.tax_rate))),
            })

        resolved_payments = []
        for p in payments_in:
            resolved_payments.append({
                "method": p.get("method", SalePayment.METHOD_CASH),
                "amount": Decimal(str(p["amount"])),
                "reference": p.get("reference", ""),
            })

        customer = Customer.objects.filter(pk=customer_id).first() if customer_id else None

        sale = create_sale(
            branch=branch,
            warehouse=warehouse,
            cashier=request.user,
            customer=customer,
            items=resolved_items,
            payments=resolved_payments,
        )
        return JsonResponse({
            "ok": True,
            "sale_id": sale.pk,
            "sale_number": sale.sale_number,
            "total": str(sale.total),
            "change_due": str(sale.change_due),
        })
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)


@login_required
@require_POST
def pos_hold_sale(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    branch = getattr(request.user, "default_branch", None)
    if not branch:
        return JsonResponse({"ok": False, "error": "No default branch."}, status=400)

    held = HeldSale.objects.create(
        branch=branch,
        cashier=request.user,
        label=payload.get("label", ""),
        cart_json=payload.get("cart", {}),
    )
    return JsonResponse({"ok": True, "held_id": held.pk})