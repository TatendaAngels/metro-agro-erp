import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.core.models import BusinessSettings, ReceiptSettings
from apps.customers.models import Customer
from apps.inventory.models import Product
from apps.inventory.services import InsufficientStockError
from apps.sales.models import HeldSale, Sale, SalePayment
from apps.sales.services import create_sale
from apps.sync.services import sync_offline_sales


@login_required
def pos_terminal(request):
    branch = getattr(request.user, "default_branch", None)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).select_related("category", "unit")
    customers = Customer.objects.filter(is_active=True)
    held = HeldSale.objects.filter(branch=branch) if branch else HeldSale.objects.none()
    return render(request, "pos/pos_full.html", {
        "products": products,
        "customers": customers,
        "held_sales": held,
        "payment_methods": SalePayment.METHOD_CHOICES,
    })


@login_required
def pos_full(request):
    branch = getattr(request.user, "default_branch", None)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).select_related("category", "unit")
    customers = Customer.objects.filter(is_active=True)
    return render(request, "pos/pos_full.html", {
        "products": products,
        "customers": customers,
        "payment_methods": SalePayment.METHOD_CHOICES,
    })


@login_required
def pos_catalog(request):
    """Full active catalog for IndexedDB offline caching."""
    qs = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).select_related("category", "unit")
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
def pos_search_products(request):
    q = (request.GET.get("q") or "").strip()
    qs = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).select_related("category", "unit")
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
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    if not isinstance(payload, dict):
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
    client_uuid = payload.get("client_transaction_uuid") or None

    if not isinstance(items_in, list) or not isinstance(payments_in, list):
        return JsonResponse({"ok": False, "error": "Items and payments must be lists."}, status=400)
    if not items_in:
        return JsonResponse({"ok": False, "error": "Cart is empty."}, status=400)

    try:
        resolved_items = []
        for row in items_in:
            if not isinstance(row, dict):
                raise TypeError("Each item must be an object.")
            product = Product.objects.get(pk=row["product_id"])
            resolved_items.append({
                "product": product,
                "quantity": Decimal(str(row["quantity"])),
                "unit_price": Decimal(str(row.get("unit_price", product.selling_price))),
                "discount": Decimal(str(row.get("discount", "0"))),
                "tax_rate": Decimal(str(row.get("tax_rate", product.tax_rate))),
            })

        resolved_payments = []
        for payment in payments_in:
            if not isinstance(payment, dict):
                raise TypeError("Each payment must be an object.")
            resolved_payments.append({
                "method": payment.get("method", SalePayment.METHOD_CASH),
                "amount": Decimal(str(payment["amount"])),
                "reference": payment.get("reference", ""),
            })

        customer = Customer.objects.filter(pk=customer_id).first() if customer_id else None

        total_cart = Decimal("0.00")
        for item in resolved_items:
            gross = (item["unit_price"] * item["quantity"]).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
            discount = (item["discount"] or Decimal("0")).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
            tax_rate = item["tax_rate"] or Decimal("0")
            taxable = gross - discount
            tax = (taxable * tax_rate / Decimal("100")).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
            total_cart += taxable + tax

        paid_total = sum(
            (payment["amount"] for payment in resolved_payments),
            Decimal("0.00"),
        )
        has_credit = any(
            payment["method"] == SalePayment.METHOD_CREDIT
            for payment in resolved_payments
        )

        if has_credit:
            if not customer:
                return JsonResponse(
                    {"ok": False, "error": "Credit sales require a customer."},
                    status=400,
                )
            if paid_total > total_cart + Decimal("0.01"):
                return JsonResponse(
                    {"ok": False, "error": "Credit amount cannot exceed total."},
                    status=400,
                )
        elif paid_total < total_cart - Decimal("0.01"):
            return JsonResponse(
                {"ok": False, "error": "Amount received is less than total."},
                status=400,
            )

        sale = create_sale(
            branch=branch,
            warehouse=warehouse,
            cashier=request.user,
            customer=customer,
            items=resolved_items,
            payments=resolved_payments,
            client_transaction_uuid=client_uuid,
        )
        return JsonResponse({
            "ok": True,
            "sale_id": sale.pk,
            "sale_number": sale.sale_number,
            "total": str(sale.total),
            "change_due": str(sale.change_due),
        })
    except (
        KeyError,
        TypeError,
        ValueError,
        InvalidOperation,
        Product.DoesNotExist,
        InsufficientStockError,
    ) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)


@login_required
@require_POST
def pos_sync(request):
    """Receive a batch of offline sales and apply them idempotently."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    branch = getattr(request.user, "default_branch", None)
    if not branch:
        return JsonResponse({"ok": False, "error": "No default branch configured."}, status=400)

    warehouse = branch.warehouses.filter(is_active=True).first()
    if not warehouse:
        return JsonResponse({"ok": False, "error": "No active warehouse for branch."}, status=400)

    device_uuid = payload.get("device_uuid") or "unknown-device"
    items = payload.get("sales") or []
    if not isinstance(items, list):
        return JsonResponse({"ok": False, "error": "Sales must be a list."}, status=400)

    batch = sync_offline_sales(
        user=request.user,
        branch=branch,
        warehouse=warehouse,
        device_uuid=device_uuid,
        items=items,
    )

    details = [
        {
            "client_transaction_uuid": item.client_transaction_uuid,
            "status": item.status,
            "message": item.message,
            "sale_number": item.sale.sale_number if item.sale_id else None,
        }
        for item in batch.items.select_related("sale").all()
    ]
    return JsonResponse({
        "ok": True,
        "batch_id": batch.pk,
        "status": batch.status,
        "applied": batch.items_applied,
        "duplicate": batch.items_duplicate,
        "failed": batch.items_failed,
        "details": details,
    })


@login_required
@require_POST
def pos_hold_sale(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    if not isinstance(payload, dict):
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


# ---- PWA files served at root with Service-Worker-Allowed: / ----

def pwa_manifest(request):
    pwa_dir = Path(settings.BASE_DIR) / "pwa"
    path = pwa_dir / "manifest.json"
    if not path.exists():
        return HttpResponse("{}", content_type="application/manifest+json")
    return HttpResponse(path.read_text(encoding="utf-8"), content_type="application/manifest+json")


def pwa_service_worker(request):
    pwa_dir = Path(settings.BASE_DIR) / "pwa"
    path = pwa_dir / "service-worker.js"
    if not path.exists():
        return HttpResponse("", content_type="application/javascript")
    response = HttpResponse(path.read_text(encoding="utf-8"), content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    return response


@login_required
def pos_receipt(request, sale_id):
    sale = get_object_or_404(
        Sale.objects.select_related("branch", "cashier", "customer").prefetch_related(
            "lines", "payments"
        ),
        pk=sale_id,
    )
    biz = BusinessSettings.get_solo()
    receipt = ReceiptSettings.get_solo()
    is_provisional = sale.is_offline_origin and sale.fiscal_status not in ("fiscalised",)
    return render(request, "pos/receipt.html", {
        "sale": sale,
        "biz": biz,
        "receipt": receipt,
        "is_provisional": is_provisional,
    })
