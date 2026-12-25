from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.models import BusinessSettings, ReceiptSettings, UnitOfMeasure
from apps.inventory.models import Product, StockMovement
from apps.inventory.services import (
    InsufficientStockError,
    issue_stock,
    receive_stock,
)
from apps.purchasing.services import receive_grn

from .forms import (
    AddStockForm,
    RemoveStockForm,
    SimpleProductForm,
    UnitForm,
    build_model_form,
)
from .forms_settings import BusinessSettings2026Form, ReceiptSettingsForm
from .registry import MODEL_MAP


@login_required
def module_list(request, slug):
    cfg = MODEL_MAP.get(slug)
    if not cfg:
        raise Http404("Module not found")

    qs = cfg.model.objects.all()
    q = (request.GET.get("q") or "").strip()
    if q and cfg.search_fields:
        query = Q()
        for field in cfg.search_fields:
            query |= Q(**{f"{field}__icontains": q})
        qs = qs.filter(query)

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    columns = []
    for field_name in cfg.list_fields:
        try:
            field = cfg.model._meta.get_field(field_name.split("__")[0])
            label = field.verbose_name.title()
        except Exception:
            label = field_name.replace("_", " ").title()
        columns.append((field_name, label))

    rows = []
    for obj in page_obj:
        cells = []
        for field_name, _ in columns:
            val = obj
            for part in field_name.split("__"):
                val = getattr(val, part, None)
            if hasattr(val, "get_full_name") or (val is not None and hasattr(val, "pk") and not isinstance(val, (int, float, str))):
                val = str(val) if val is not None else "—"
            cells.append(val if val not in (None, "") else "—")
        rows.append({"obj": obj, "cells": cells})

    return render(request, "webui/list.html", {
        "cfg": cfg,
        "columns": columns,
        "rows": rows,
        "page_obj": page_obj,
        "q": q,
        "total_count": qs.count(),
    })


@login_required
def module_create(request, slug):
    cfg = MODEL_MAP.get(slug)
    if not cfg:
        raise Http404("Module not found")
    if not cfg.form_fields:
        messages.error(request, "This module is read-only.")
        return redirect("webui:list", slug=slug)

    FormClass = build_model_form(cfg)
    form = FormClass(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if hasattr(obj, "created_by_id") and not obj.created_by_id:
            obj.created_by = request.user
        if hasattr(obj, "received_by_id") and not obj.received_by_id:
            obj.received_by = request.user
        obj.save()
        messages.success(request, f"{cfg.singular} created successfully.")
        return redirect("webui:list", slug=slug)

    return render(request, "webui/form.html", {
        "cfg": cfg,
        "form": form,
        "is_edit": False,
    })


@login_required
def module_edit(request, slug, pk):
    cfg = MODEL_MAP.get(slug)
    if not cfg:
        raise Http404("Module not found")
    obj = get_object_or_404(cfg.model, pk=pk)

    FormClass = build_model_form(cfg)
    form = FormClass(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{cfg.singular} updated successfully.")
        return redirect("webui:list", slug=slug)

    return render(request, "webui/form.html", {
        "cfg": cfg,
        "form": form,
        "obj": obj,
        "is_edit": True,
    })


@login_required
def grn_receive_action(request, pk):
    from apps.purchasing.models import GoodsReceivedNote
    grn = get_object_or_404(GoodsReceivedNote, pk=pk)
    if not grn.stock_applied:
        receive_grn(grn, user=request.user)
        messages.success(request, f"Stock applied for {grn.grn_number}.")
    else:
        messages.info(request, "Stock already applied.")
    return redirect("webui:list", slug="goods-received")


@login_required
def business_settings_view(request):
    biz = BusinessSettings.get_solo()
    return redirect(f"/admin/core/businesssettings/{biz.pk}/change/")


@login_required
def business_settings_2026(request):
    biz = BusinessSettings.get_solo()
    form = BusinessSettings2026Form(
        request.POST or None,
        request.FILES or None,
        instance=biz,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Business Settings saved successfully.")
        return redirect("webui:business_settings")
    return render(request, "webui/business_settings.html", {
        "form": form,
        "biz": biz,
    })
    from apps.inventory.services import (
    approve_stock_count, dispatch_transfer, receive_transfer,
)
from apps.inventory.models import StockCount, StockTransfer


@login_required
def transfer_dispatch(request, pk):
    transfer = get_object_or_404(StockTransfer, pk=pk)
    try:
        dispatch_transfer(transfer, user=request.user)
        messages.success(request, f"Transfer {transfer.reference} dispatched.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("webui:list", slug="stock-transfers")


@login_required
def transfer_receive(request, pk):
    transfer = get_object_or_404(StockTransfer, pk=pk)
    try:
        receive_transfer(transfer, user=request.user)
        messages.success(request, f"Transfer {transfer.reference} received.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("webui:list", slug="stock-transfers")


@login_required
def stock_count_approve(request, pk):
    count = get_object_or_404(StockCount, pk=pk)
    try:
        approve_stock_count(count, user=request.user)
        messages.success(request, f"Stock count #{count.pk} approved and variances posted.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("webui:list", slug="stock-counts")


@login_required
def simple_products(request):
    """Friendly product list with pictures, search, and stock badges."""
    q = (request.GET.get("q") or "").strip()
    qs = Product.objects.select_related("category", "unit").order_by("name")
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q)
        )
    products = qs[:200]
    return render(request, "webui/simple_products.html", {
        "products": products,
        "q": q,
        "total": qs.count(),
    })


@login_required
def simple_product_create(request):
    form = SimpleProductForm(
        request.POST or None,
        request.FILES or None,
        user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        opening = product.stock_on_hand or 0
        chosen_warehouse = form.cleaned_data.get("warehouse")

        if opening < 0:
            form.add_error("stock_on_hand", "Opening stock cannot be negative.")
        elif opening > 0 and not chosen_warehouse:
            form.add_error(
                "warehouse",
                "Please choose where the opening stock is located so we can track it correctly.",
            )
        else:
            with transaction.atomic():
                # Stock must enter via the ledger, not directly.
                product.stock_on_hand = 0
                product.track_batch = False
                product.track_expiry = False
                product.tax_rate = product.tax_rate or 0
                product.status = Product.STATUS_ACTIVE
                product.save()

                if opening > 0:
                    receive_stock(
                        product=product,
                        branch=chosen_warehouse.branch,
                        warehouse=chosen_warehouse,
                        quantity=opening,
                        unit_cost=product.purchase_price or 0,
                        movement_type=StockMovement.TYPE_OPENING,
                        reason="Opening stock added when creating product",
                        user=request.user,
                    )

            messages.success(
                request,
                f"Product '{product.name}' saved with code {product.sku}.",
            )
            return redirect("webui:simple_products")

    return render(request, "webui/simple_product_form.html", {
        "form": form, "is_edit": False,
    })


@login_required
def simple_product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = SimpleProductForm(
        request.POST or None,
        request.FILES or None,
        instance=product,
        user=request.user,
    )
    form.fields["stock_on_hand"].required = False
    if request.method == "POST" and form.is_valid():
        current_stock = Product.objects.only("stock_on_hand").get(
            pk=product.pk
        ).stock_on_hand
        obj = form.save(commit=False)
        obj.stock_on_hand = current_stock
        obj.save()
        messages.success(request, f"Product '{obj.name}' updated.")
        return redirect("webui:simple_products")

    return render(request, "webui/simple_product_form.html", {
        "form": form, "product": product, "is_edit": True,
    })


@login_required
def add_stock(request):
    product_id = request.GET.get("product")
    initial_product = (
        Product.objects.filter(
            pk=product_id,
            status=Product.STATUS_ACTIVE,
        ).first()
        if product_id
        else None
    )

    form = AddStockForm(
        request.POST or None,
        user=request.user,
        product=initial_product,
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        product = data["product"]
        warehouse = data["warehouse"]
        try:
            receive_stock(
                product=product,
                branch=warehouse.branch,
                warehouse=warehouse,
                quantity=data["quantity"],
                unit_cost=data["unit_cost"] or product.purchase_price,
                movement_type=StockMovement.TYPE_RECEIPT,
                batch_number=data.get("batch_number") or "",
                expiry_date=data.get("expiry_date"),
                reason=data.get("reason") or "Stock added by staff",
                reference_type="ManualAddStock",
                user=request.user,
            )
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(
                request,
                f"Added {data['quantity']} {product.unit.code} of {product.name} to {warehouse.name}.",
            )
            return redirect("webui:simple_products")

    return render(request, "webui/add_stock.html", {"form": form})


@login_required
def simple_units(request):
    units = UnitOfMeasure.objects.all().order_by("name")
    return render(request, "webui/simple_units.html", {"units": units})


@login_required
def simple_unit_create(request):
    form = UnitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Unit saved.")
        return redirect("webui:simple_units")
    return render(request, "webui/simple_unit_form.html", {
        "form": form, "is_edit": False,
    })


@login_required
def simple_unit_edit(request, pk):
    unit = get_object_or_404(UnitOfMeasure, pk=pk)
    form = UnitForm(request.POST or None, instance=unit)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Unit updated.")
        return redirect("webui:simple_units")
    return render(request, "webui/simple_unit_form.html", {
        "form": form, "unit": unit, "is_edit": True,
    })


@login_required
def receipt_designer(request):
    receipt_settings = ReceiptSettings.get_solo()
    form = ReceiptSettingsForm(request.POST or None, instance=receipt_settings)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Receipt settings saved.")
        return redirect("webui:receipt_designer")
    return render(request, "webui/receipt_designer.html", {
        "form": form,
        "receipt": receipt_settings,
        "biz": BusinessSettings.get_solo(),
    })


@login_required
def stock_hub(request):
    """Simple stock management screen."""
    low_stock = Product.objects.filter(
        status=Product.STATUS_ACTIVE,
        stock_on_hand__gt=0,
        stock_on_hand__lte=F("reorder_level"),
    ).select_related("unit")
    out_of_stock = Product.objects.filter(
        status=Product.STATUS_ACTIVE,
        stock_on_hand__lte=0,
    ).select_related("unit")
    recent_movements = StockMovement.objects.select_related(
        "product", "product__unit", "branch", "warehouse"
    )[:15]

    return render(request, "webui/stock_hub.html", {
        "low_stock": low_stock,
        "out_of_stock": out_of_stock,
        "recent_movements": recent_movements,
    })


@login_required
def remove_stock(request):
    form = RemoveStockForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        reason_label = dict(RemoveStockForm.REASON_CHOICES)[data["reason_type"]]
        note = data["note"].strip()
        reason = f"{reason_label}: {note}" if note else reason_label
        movement_type = {
            "damage": StockMovement.TYPE_DAMAGE,
            "expiry": StockMovement.TYPE_EXPIRY,
            "correction": StockMovement.TYPE_ADJUSTMENT,
            "other": StockMovement.TYPE_ADJUSTMENT,
        }[data["reason_type"]]

        try:
            issue_stock(
                product=data["product"],
                branch=data["warehouse"].branch,
                warehouse=data["warehouse"],
                quantity=data["quantity"],
                movement_type=movement_type,
                reference_type="ManualRemoveStock",
                reason=reason,
                user=request.user,
            )
        except (InsufficientStockError, ValueError) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(
                request,
                f"Removed {data['quantity']} {data['product'].unit.code} of "
                f"{data['product'].name} ({reason_label}).",
            )
            return redirect("webui:stock_hub")

    return render(request, "webui/remove_stock.html", {"form": form})