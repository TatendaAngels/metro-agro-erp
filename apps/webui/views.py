from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.models import BusinessSettings
from apps.inventory.models import Product
from apps.purchasing.services import receive_grn

from .forms import build_model_form
from .forms_settings import BusinessSettings2026Form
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