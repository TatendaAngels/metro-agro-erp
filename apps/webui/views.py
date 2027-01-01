import csv
import io
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import F, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.accounting.models import Account, Expense, JournalEntry
from apps.accounting.services import (
    MissingAccountMappingError,
    UnbalancedEntryError,
    post_customer_payment_journal,
    post_journal_entry,
)
from apps.core.models import (
    BusinessSettings,
    Category,
    ReceiptSettings,
    UnitOfMeasure,
)
from apps.customers.models import Customer, CustomerPayment
from apps.inventory.models import Product, StockMovement
from apps.inventory.services import (
    InsufficientStockError,
    issue_stock,
    receive_stock,
)
from apps.purchasing.models import (
    GoodsReceivedNote,
    GoodsReceivedNoteLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    PurchaseReturnLine,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierPayment,
)
from apps.purchasing.services import (
    ReceivingError,
    process_purchase_return,
    receive_grn,
    record_supplier_payment,
)
from apps.sales.models import (
    CashReconciliation,
    Quotation,
    QuotationLine,
    Sale,
    SaleLine,
    SaleReturn,
)
from apps.sales.services import (
    finalise_cash_reconciliation,
    process_sale_return,
)

from .forms import (
    AddStockForm,
    OpeningBalanceForm,
    RemoveStockForm,
    ReceiveGoodsForm,
    SimpleCustomerForm,
    SimpleExpenseForm,
    SimplePurchaseOrderForm,
    SimplePurchaseReturnForm,
    SimpleProductForm,
    SimpleSupplierForm,
    SimpleSupplierInvoiceForm,
    SimpleSupplierPaymentForm,
    SimpleSaleReturnForm,
    SimpleQuotationForm,
    SimpleCashShiftForm,
    SimpleCustomerPaymentForm,
    SimpleUserCreateForm,
    SimpleUserEditForm,
    UnitForm,
    build_model_form,
)
from .forms_settings import BusinessSettings2026Form, ReceiptSettingsForm
from .registry import MODEL_MAP
from . import io_services
from . import report_services
from .permissions import role_in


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
def opening_balances(request):
    biz = BusinessSettings.get_solo()
    total_inventory = sum(
        (
            (product.stock_on_hand or Decimal("0.00"))
            * (product.purchase_price or Decimal("0.00"))
            for product in Product.objects.all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    already_posted = JournalEntry.objects.filter(
        reference_type="OpeningBalance",
        status=JournalEntry.STATUS_POSTED,
    ).first()

    form = OpeningBalanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if already_posted:
            messages.warning(
                request,
                "Opening balances have already been posted. Reverse the existing entry first if you need to change it.",
            )
            return redirect("webui:opening_balances")

        cash = form.cleaned_data["opening_cash"]
        bank = form.cleaned_data["opening_bank"]
        notes = form.cleaned_data["notes"] or "Opening balances"
        total_debit = total_inventory + cash + bank
        if total_debit <= 0:
            messages.info(request, "Nothing to post: no opening inventory, cash, or bank.")
            return redirect("webui:opening_balances")

        lines = []
        if total_inventory > 0:
            if not biz.inventory_account:
                messages.error(request, "Inventory account is not mapped in Business Settings.")
                return redirect("webui:opening_balances")
            lines.append({
                "account": biz.inventory_account,
                "debit": total_inventory,
                "credit": 0,
                "description": "Opening inventory",
            })
        if cash > 0:
            if not biz.cash_account:
                messages.error(request, "Cash account is not mapped in Business Settings.")
                return redirect("webui:opening_balances")
            lines.append({
                "account": biz.cash_account,
                "debit": cash,
                "credit": 0,
                "description": "Opening cash",
            })
        if bank > 0:
            if not biz.bank_account:
                messages.error(request, "Bank account is not mapped in Business Settings.")
                return redirect("webui:opening_balances")
            lines.append({
                "account": biz.bank_account,
                "debit": bank,
                "credit": 0,
                "description": "Opening bank / mobile money",
            })

        try:
            with transaction.atomic():
                BusinessSettings.objects.select_for_update().get(pk=biz.pk)
                already_posted = JournalEntry.objects.filter(
                    reference_type="OpeningBalance",
                    status=JournalEntry.STATUS_POSTED,
                ).first()
                if already_posted:
                    messages.warning(
                        request,
                        "Opening balances have already been posted. Reverse the existing entry first if you need to change it.",
                    )
                    return redirect("webui:opening_balances")

                equity_acc = Account.objects.filter(
                    account_type=Account.TYPE_EQUITY,
                    is_active=True,
                ).order_by("code").first()
                if not equity_acc:
                    equity_acc, _ = Account.objects.get_or_create(
                        code="3000",
                        defaults={
                            "name": "Owner's Equity",
                            "account_type": Account.TYPE_EQUITY,
                            "is_active": True,
                        },
                    )
                if equity_acc.account_type != Account.TYPE_EQUITY or not equity_acc.is_active:
                    messages.error(
                        request,
                        "Account code 3000 already exists but is not an active equity account. Configure an equity account and try again.",
                    )
                    return redirect("webui:opening_balances")

                lines.append({
                    "account": equity_acc,
                    "debit": 0,
                    "credit": total_debit,
                    "description": "Opening capital / equity",
                })
                entry = post_journal_entry(
                    date=timezone.localdate(),
                    description=f"Opening Balances: {notes}",
                    lines=lines,
                    reference_type="OpeningBalance",
                    reference_id="OPEN",
                    user=request.user,
                )
        except (
            IntegrityError,
            MissingAccountMappingError,
            UnbalancedEntryError,
            ValueError,
        ) as exc:
            messages.error(request, f"Could not post opening balances: {exc}")
            return redirect("webui:opening_balances")

        messages.success(
            request,
            f"Opening balances posted as journal entry {entry.entry_number}.",
        )
        return redirect("webui:opening_balances")

    return render(request, "webui/opening_balances.html", {
        "form": form,
        "total_inventory": total_inventory,
        "already_posted": already_posted,
        "biz": biz,
    })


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


@login_required
def import_export_home(request):
    return render(request, "webui/import_export.html")


@login_required
def download_template_csv(request, kind):
    if kind == "products":
        headers = io_services.PRODUCT_IMPORT_HEADERS
        example = [
            "Maize Seed 10kg", "SEED-MAIZE-10", "Seeds", "kg",
            "12.50", "8.00", "20", "5", "Hybrid maize seed",
        ]
        filename = "products_import_template.csv"
    else:
        return HttpResponse(status=404)

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerow(example)
    response = HttpResponse(output.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def import_products_preview(request):
    if request.method != "POST" or not request.FILES.get("file"):
        messages.error(request, "Please choose a CSV file to upload.")
        return redirect("webui:import_export_home")

    uploaded = request.FILES["file"]
    try:
        decoded = uploaded.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(request, "The uploaded file must be a UTF-8 encoded CSV.")
        return redirect("webui:import_export_home")

    reader = csv.DictReader(io.StringIO(decoded))
    rows = list(reader)
    valid_rows, errors = io_services.validate_product_rows(rows)
    request.session["pending_product_import"] = [
        {
            "name": row["name"],
            "item_code": row["item_code"],
            "category": row["category"].pk,
            "unit": row["unit"].pk,
            "selling_price": str(row["selling_price"]),
            "purchase_price": str(row["purchase_price"]),
            "opening_stock": str(row["opening_stock"]),
            "reorder_level": str(row["reorder_level"]),
            "description": row["description"],
            "row": row["row"],
        }
        for row in valid_rows
    ]

    return render(request, "webui/import_preview.html", {
        "valid_count": len(valid_rows),
        "error_count": len(errors),
        "errors": errors,
        "valid_rows": valid_rows[:20],
    })


@login_required
def import_products_confirm(request):
    if request.method != "POST":
        return redirect("webui:import_export_home")

    pending = request.session.get("pending_product_import") or []
    if not pending:
        messages.warning(request, "Nothing to import.")
        return redirect("webui:import_export_home")

    hydrated = []
    missing_references = []
    for row in pending:
        category = Category.objects.filter(pk=row["category"]).first()
        unit = UnitOfMeasure.objects.filter(pk=row["unit"]).first()
        if not category or not unit:
            missing_references.append(row.get("name") or row.get("item_code"))
            continue
        hydrated.append({
            "name": row["name"],
            "item_code": row["item_code"],
            "category": category,
            "unit": unit,
            "selling_price": Decimal(row["selling_price"]),
            "purchase_price": Decimal(row["purchase_price"]),
            "opening_stock": Decimal(row["opening_stock"]),
            "reorder_level": Decimal(row["reorder_level"]),
            "description": row["description"],
        })

    if missing_references:
        messages.error(
            request,
            "Some category or unit selections no longer exist. Upload the CSV again "
            "after refreshing the affected rows.",
        )
        return redirect("webui:import_export_home")

    created, skipped_stock = io_services.import_products_from_valid_rows(
        hydrated,
        request.user,
    )
    request.session.pop("pending_product_import", None)
    message = f"Imported {created} product(s)."
    if skipped_stock:
        message += f" {skipped_stock} had opening stock skipped (no warehouse)."
    messages.success(request, message)
    return redirect("webui:simple_products")


@login_required
def export_products_csv_view(request):
    csv_data = io_services.export_products_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="products.csv"'
    return response


@login_required
def export_customers_csv_view(request):
    csv_data = io_services.export_customers_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="customers.csv"'
    return response


@login_required
def export_stock_csv_view(request):
    csv_data = io_services.export_stock_movements_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="stock_movements.csv"'
    return response


@login_required
def export_sales_csv_view(request):
    csv_data = io_services.export_sales_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="sales.csv"'
    return response


@login_required
def export_excel_view(request):
    workbook_buffer = io_services.export_workbook_xlsx()
    response = HttpResponse(
        workbook_buffer.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = (
        'attachment; filename="metro_agro_erp_export.xlsx"'
    )
    return response


@login_required
def simple_customers(request):
    q = (request.GET.get("q") or "").strip()
    queryset = Customer.objects.all().order_by("name")
    if q:
        queryset = queryset.filter(Q(name__icontains=q) | Q(phone__icontains=q))
    return render(request, "webui/simple_customers.html", {
        "customers": queryset[:200],
        "q": q,
        "total": queryset.count(),
    })


@login_required
def simple_customer_create(request):
    initial = {}
    branch = getattr(request.user, "default_branch", None)
    if branch:
        initial["branch"] = branch.pk
    form = SimpleCustomerForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        messages.success(request, f"Customer '{customer.name}' saved.")
        return redirect("webui:simple_customers")
    return render(request, "webui/simple_customer_form.html", {
        "form": form,
        "is_edit": False,
    })


@login_required
def simple_customer_edit(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    form = SimpleCustomerForm(request.POST or None, instance=customer)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Customer updated.")
        return redirect("webui:simple_customers")
    return render(request, "webui/simple_customer_form.html", {
        "form": form,
        "customer": customer,
        "is_edit": True,
    })


@login_required
def simple_customer_payments(request):
    payments = CustomerPayment.objects.select_related(
        "customer", "received_by"
    ).order_by("-payment_date")[:200]
    return render(request, "webui/simple_customer_payments.html", {
        "payments": payments,
    })


@login_required
def simple_customer_payment_create(request):
    form = SimpleCustomerPaymentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        payment = form.save(commit=False)
        payment.received_by = request.user
        payment.save()

        entry, posting_error = post_customer_payment_journal(
            payment,
            BusinessSettings.get_solo(),
            user=request.user,
        )
        if entry:
            messages.success(
                request,
                f"Customer payment of {payment.amount} recorded and posted for {payment.customer.name}.",
            )
        elif posting_error == "already_posted":
            messages.success(
                request,
                f"Customer payment of {payment.amount} recorded for {payment.customer.name}; its ledger entry was already posted.",
            )
        else:
            messages.warning(
                request,
                f"Customer payment recorded for {payment.customer.name}, but not posted to the accounting ledger: {posting_error}",
            )
        return redirect("webui:simple_customer_payments")

    return render(request, "webui/simple_customer_payment_form.html", {
        "form": form,
    })


@login_required
def simple_expenses(request):
    expenses = Expense.objects.select_related(
        "account", "paid_from", "branch"
    ).order_by("-date")[:200]
    return render(request, "webui/simple_expenses.html", {
        "expenses": expenses,
    })


@login_required
def simple_expense_create(request):
    initial = {}
    branch = getattr(request.user, "default_branch", None)
    if branch:
        initial["branch"] = branch.pk
    form = SimpleExpenseForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        expense = form.save(commit=False)
        expense.recorded_by = request.user
        expense.save()

        from apps.accounting.services import post_expense

        try:
            journal_entry, posting_error = post_expense(
                expense,
                BusinessSettings.get_solo(),
                user=request.user,
            )
        except MissingAccountMappingError as exc:
            messages.warning(
                request,
                f"Expense saved, but not posted to the accounting ledger: {exc}",
            )
        except (UnbalancedEntryError, ValueError) as exc:
            messages.error(
                request,
                f"Expense saved, but its accounting entry could not be posted: {exc}",
            )
        else:
            if journal_entry:
                expense.journal_entry = journal_entry
                expense.save(update_fields=["journal_entry"])
                messages.success(request, "Expense saved and posted to the accounting ledger.")
            else:
                messages.error(
                    request,
                    f"Expense saved, but its accounting entry could not be posted: {posting_error}",
                )
        return redirect("webui:simple_expenses")
    return render(request, "webui/simple_expense_form.html", {
        "form": form,
        "is_edit": False,
    })


@login_required
def purchase_order_print(request, pk):
    po = get_object_or_404(
        PurchaseOrder.objects.select_related(
            "supplier", "branch", "created_by"
        ).prefetch_related("lines__product"),
        pk=pk,
    )
    lines = list(po.lines.all())
    total = Decimal("0")
    for line in lines:
        line.line_total = line.quantity * line.unit_cost
        total += line.line_total
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_po.html", {
        "po": po,
        "biz": biz,
        "lines": lines,
        "total": total,
    })


@login_required
def grn_print(request, pk):
    grn = get_object_or_404(
        GoodsReceivedNote.objects.select_related(
            "supplier", "branch", "warehouse", "received_by"
        ).prefetch_related("lines__product"),
        pk=pk,
    )
    lines = list(grn.lines.all())
    total = Decimal("0")
    for line in lines:
        line.line_total = line.quantity * line.unit_cost
        total += line.line_total
    biz = BusinessSettings.get_solo()
    receipt = ReceiptSettings.get_solo()
    return render(
        request, "webui/print_grn.html",
        {
            "grn": grn,
            "biz": biz,
            "receipt": receipt,
            "lines": lines,
            "total": total,
        },
    )


@login_required
def simple_purchase_orders(request):
    qs = PurchaseOrder.objects.select_related(
        "supplier", "branch"
    ).order_by("-created_at")
    return render(request, "webui/simple_purchase_orders.html", {"orders": qs[:200]})


@login_required
def simple_grns(request):
    qs = GoodsReceivedNote.objects.select_related(
        "supplier", "branch", "warehouse"
    ).order_by("-created_at")
    return render(request, "webui/simple_grns.html", {"grns": qs[:200]})


@login_required
def receive_goods(request):
    form = ReceiveGoodsForm(request.POST or None, user=request.user)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).order_by("name")

    if request.method == "POST" and form.is_valid():
        product_ids = request.POST.getlist("line_product[]")
        quantities = request.POST.getlist("line_quantity[]")
        unit_costs = request.POST.getlist("line_unit_cost[]")
        batches = request.POST.getlist("line_batch[]")
        expiries = request.POST.getlist("line_expiry[]")
        line_values = (product_ids, quantities, unit_costs, batches, expiries)

        if len({len(values) for values in line_values}) != 1:
            messages.error(request, "Each product line must include all its fields.")
            return render(request, "webui/receive_goods.html", {
                "form": form,
                "products": products,
            })

        quantity_field = forms.DecimalField(
            max_digits=18,
            decimal_places=3,
            min_value=Decimal("0.001"),
        )
        unit_cost_field = forms.DecimalField(
            max_digits=18,
            decimal_places=6,
            min_value=Decimal("0"),
        )
        product_id_field = forms.IntegerField(min_value=1)
        expiry_field = forms.DateField(required=False)
        lines = []
        line_errors = []

        for idx, (product_id_text, quantity_text, unit_cost_text, batch_text, expiry_text) in enumerate(
            zip(product_ids, quantities, unit_costs, batches, expiries),
            start=1,
        ):
            row_values = (
                product_id_text,
                quantity_text,
                unit_cost_text,
                batch_text,
                expiry_text,
            )
            if not any(value.strip() for value in row_values):
                continue
            if not product_id_text.strip():
                line_errors.append(f"Line {idx}: choose a product.")
                continue

            try:
                product_id = product_id_field.clean(product_id_text)
                quantity = quantity_field.clean(quantity_text)
                unit_cost = unit_cost_field.clean(unit_cost_text or "0")
                expiry_date = expiry_field.clean(expiry_text)
            except ValidationError as exc:
                line_errors.append(f"Line {idx}: {exc.messages[0]}")
                continue

            product = products.filter(pk=product_id).first()
            if product is None:
                line_errors.append(f"Line {idx}: choose an active product.")
                continue

            batch_number = batch_text.strip()
            if len(batch_number) > 80:
                line_errors.append(f"Line {idx}: batch number must be 80 characters or fewer.")
                continue
            if product.track_batch and not batch_number:
                line_errors.append(f"Line {idx}: {product.name} requires a batch number.")
                continue
            if product.track_batch and product.track_expiry and not expiry_date:
                line_errors.append(f"Line {idx}: {product.name} requires an expiry date.")
                continue

            lines.append({
                "product": product,
                "quantity": quantity,
                "unit_cost": unit_cost,
                "batch_number": batch_number,
                "expiry_date": expiry_date,
            })

        for line_error in line_errors:
            messages.error(request, line_error)
        if line_errors:
            return render(request, "webui/receive_goods.html", {
                "form": form,
                "products": products,
            })
        if not lines:
            messages.error(request, "Please add at least one product line with a quantity.")
            return render(request, "webui/receive_goods.html", {
                "form": form,
                "products": products,
            })

        purchase_order = form.cleaned_data.get("purchase_order")
        if purchase_order:
            purchase_order_lines = list(
                purchase_order.lines.select_related("product").order_by("pk")
            )
            remaining_by_line = {
                line.pk: max(
                    line.quantity - (line.quantity_received or Decimal("0")),
                    Decimal("0"),
                )
                for line in purchase_order_lines
            }
            mapped_lines = []
            po_line_errors = []

            for received_line in lines:
                matching_lines = [
                    line for line in purchase_order_lines
                    if line.product_id == received_line["product"].pk
                ]
                if not matching_lines:
                    po_line_errors.append(
                        f"{received_line['product'].name} is not on "
                        f"purchase order {purchase_order.po_number}."
                    )
                    continue

                quantity_left = received_line["quantity"]
                for po_line in matching_lines:
                    if quantity_left <= 0:
                        break
                    capacity = remaining_by_line[po_line.pk]
                    if capacity <= 0:
                        continue
                    quantity_for_line = min(quantity_left, capacity)
                    mapped_line = dict(received_line)
                    mapped_line["quantity"] = quantity_for_line
                    mapped_line["purchase_order_line"] = po_line
                    mapped_lines.append(mapped_line)
                    remaining_by_line[po_line.pk] -= quantity_for_line
                    quantity_left -= quantity_for_line

                if quantity_left > 0:
                    mapped_line = dict(received_line)
                    mapped_line["quantity"] = quantity_left
                    mapped_line["purchase_order_line"] = matching_lines[-1]
                    mapped_lines.append(mapped_line)

            if po_line_errors:
                for line_error in po_line_errors:
                    messages.error(request, line_error)
                return render(request, "webui/receive_goods.html", {
                    "form": form,
                    "products": products,
                })
            lines = mapped_lines

        today = timezone.localdate().strftime("%Y%m%d")
        last = GoodsReceivedNote.objects.filter(
            grn_number__startswith=f"GRN{today}-"
        ).aggregate(m=Max("grn_number"))["m"]
        seq = int(last.split("-")[-1]) + 1 if last else 1
        grn_number = f"GRN{today}-{seq:05d}"

        try:
            with transaction.atomic():
                grn = GoodsReceivedNote.objects.create(
                    grn_number=grn_number,
                    supplier=(
                        form.cleaned_data["supplier"]
                        or (purchase_order.supplier if purchase_order else None)
                    ),
                    purchase_order=purchase_order,
                    branch=form.cleaned_data["branch"],
                    warehouse=form.cleaned_data["warehouse"],
                    received_date=form.cleaned_data["received_date"],
                    notes=form.cleaned_data.get("notes") or "",
                    received_by=request.user,
                )
                GoodsReceivedNoteLine.objects.bulk_create([
                    GoodsReceivedNoteLine(
                        grn=grn,
                        product=line["product"],
                        quantity=line["quantity"],
                        unit_cost=line["unit_cost"],
                        batch_number=line["batch_number"],
                        expiry_date=line["expiry_date"],
                        purchase_order_line=line.get("purchase_order_line"),
                    )
                    for line in lines
                ])
                receive_grn(grn, user=request.user)
        except (ReceivingError, ValueError) as exc:
            messages.error(request, str(exc))
        except IntegrityError:
            messages.error(request, "Could not save this receipt because its data conflicts. Please retry.")
        else:
            messages.success(request, f"Goods received: {grn.grn_number}. Stock updated.")
            return redirect("webui:grn_print", pk=grn.pk)

    return render(request, "webui/receive_goods.html", {
        "form": form,
        "products": products,
    })


@login_required
def stock_update_import_preview(request):
    if request.method != "POST" or not request.FILES.get("file"):
        messages.error(request, "Please choose a CSV or Excel file to upload.")
        return redirect("webui:import_export_home")

    from zipfile import BadZipFile
    from xml.etree.ElementTree import ParseError

    from openpyxl.utils.exceptions import InvalidFileException

    uploaded = request.FILES["file"]
    try:
        rows = io_services.read_uploaded_rows(uploaded)
    except (
        BadZipFile,
        InvalidFileException,
        OSError,
        ParseError,
        TypeError,
        UnicodeDecodeError,
        ValueError,
    ) as exc:
        messages.error(request, f"Could not read file: {exc}")
        return redirect("webui:import_export_home")

    valid_rows, errors = io_services.validate_stock_update_rows(rows)
    request.session["pending_stock_update"] = [
        {
            "product_pk": row["product"].pk,
            "quantity_added": str(row["quantity_added"]),
            "unit_cost": str(row["unit_cost"]),
            "batch_number": row["batch_number"],
            "expiry_date": row["expiry_date"].isoformat() if row["expiry_date"] else "",
            "note": row["note"],
            "current_stock": str(row["current_stock"]),
            "new_stock": str(row["new_stock"]),
        }
        for row in valid_rows
    ]

    return render(request, "webui/stock_update_preview.html", {
        "valid_rows": valid_rows,
        "valid_count": len(valid_rows),
        "errors": errors,
        "error_count": len(errors),
    })


@login_required
def stock_update_import_confirm(request):
    if request.method != "POST":
        return redirect("webui:import_export_home")

    pending = request.session.get("pending_stock_update") or []
    if not pending:
        messages.warning(request, "Nothing to import.")
        return redirect("webui:import_export_home")
    if not isinstance(pending, list):
        messages.error(request, "The pending stock import is invalid. Upload the file again.")
        return redirect("webui:import_export_home")

    quantity_field = forms.DecimalField(
        max_digits=18,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )
    unit_cost_field = forms.DecimalField(
        max_digits=18,
        decimal_places=6,
        min_value=Decimal("0"),
    )
    product_id_field = forms.IntegerField(min_value=1)
    expiry_field = forms.DateField(required=False)
    hydrated = []
    invalid_rows = []

    for row_number, row in enumerate(pending, start=1):
        if not isinstance(row, dict):
            invalid_rows.append(f"Pending row {row_number} is invalid.")
            continue

        try:
            product_id = product_id_field.clean(row.get("product_pk"))
            quantity = quantity_field.clean(row.get("quantity_added"))
            unit_cost = unit_cost_field.clean(row.get("unit_cost"))
            expiry_date = expiry_field.clean(row.get("expiry_date") or "")
        except ValidationError:
            invalid_rows.append(
                f"Pending row {row_number} has invalid quantity, cost, or expiry data."
            )
            continue

        product = Product.objects.filter(
            pk=product_id,
            status=Product.STATUS_ACTIVE,
        ).first()
        if product is None:
            invalid_rows.append(
                f"The product for pending row {row_number} is no longer active."
            )
            continue

        batch_number = str(row.get("batch_number") or "").strip()
        if len(batch_number) > 80:
            invalid_rows.append(f"Pending row {row_number} has an invalid batch number.")
            continue
        if product.track_batch and not batch_number:
            invalid_rows.append(f"Product {product.sku} requires a batch number.")
            continue
        if product.track_expiry and not expiry_date:
            invalid_rows.append(f"Product {product.sku} requires an expiry date.")
            continue

        hydrated.append({
            "product": product,
            "quantity_added": quantity,
            "unit_cost": unit_cost,
            "batch_number": batch_number,
            "expiry_date": expiry_date,
            "note": str(row.get("note") or "").strip(),
        })

    if invalid_rows:
        for error in invalid_rows:
            messages.error(request, error)
        messages.error(request, "No stock was imported. Upload and preview the file again.")
        request.session.pop("pending_stock_update", None)
        return redirect("webui:import_export_home")
    if not hydrated:
        messages.warning(request, "Nothing to import.")
        request.session.pop("pending_stock_update", None)
        return redirect("webui:import_export_home")

    try:
        applied = io_services.import_stock_update_rows(hydrated, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    except IntegrityError:
        messages.error(request, "The stock update could not be saved because of a data conflict.")
    else:
        request.session.pop("pending_stock_update", None)
        messages.success(
            request,
            f"Stock updated for {applied} item(s). Quantities were added, not overwritten.",
        )

    return redirect("webui:simple_products")


@login_required
def download_stock_update_template(request):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(io_services.STOCK_UPDATE_HEADERS)
    writer.writerow([
        "SEED-MAIZE-10",
        "5",
        "8.00",
        "",
        "",
        "Bought 5 more from supplier",
    ])
    response = HttpResponse(output.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = (
        'attachment; filename="stock_update_template.csv"'
    )
    return response


@login_required
def export_current_stock_csv_view(request):
    csv_data = io_services.export_current_stock_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="current_stock.csv"'
    return response


@login_required
def simple_suppliers(request):
    q = (request.GET.get("q") or "").strip()
    qs = Supplier.objects.all().order_by("name")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q))
    return render(request, "webui/simple_suppliers.html", {
        "suppliers": qs[:200],
        "q": q,
        "total": qs.count(),
    })


@login_required
def simple_supplier_create(request):
    form = SimpleSupplierForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Supplier saved.")
        return redirect("webui:simple_suppliers")
    return render(request, "webui/simple_supplier_form.html", {
        "form": form,
        "is_edit": False,
    })


@login_required
def simple_supplier_edit(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    form = SimpleSupplierForm(request.POST or None, instance=supplier)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Supplier updated.")
        return redirect("webui:simple_suppliers")
    return render(request, "webui/simple_supplier_form.html", {
        "form": form,
        "supplier": supplier,
        "is_edit": True,
    })


@login_required
def simple_purchase_order_create(request):
    form = SimplePurchaseOrderForm(request.POST or None, user=request.user)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).order_by("name")

    if request.method == "POST" and form.is_valid():
        product_ids = request.POST.getlist("line_product[]")
        quantities = request.POST.getlist("line_quantity[]")
        unit_costs = request.POST.getlist("line_unit_cost[]")

        if len({len(product_ids), len(quantities), len(unit_costs)}) != 1:
            messages.error(request, "Each purchase order line must include all its fields.")
            return render(request, "webui/simple_purchase_order_form.html", {
                "form": form,
                "products": products,
            })

        product_id_field = forms.IntegerField(min_value=1)
        quantity_field = forms.DecimalField(
            max_digits=18,
            decimal_places=3,
            min_value=Decimal("0.001"),
        )
        unit_cost_field = forms.DecimalField(
            max_digits=18,
            decimal_places=6,
            min_value=Decimal("0"),
        )
        lines = []
        line_errors = []

        for row_number, (product_id_raw, quantity_raw, cost_raw) in enumerate(
            zip(product_ids, quantities, unit_costs),
            start=1,
        ):
            product_id_raw = product_id_raw.strip()
            quantity_raw = quantity_raw.strip()
            cost_raw = cost_raw.strip()
            if not any((product_id_raw, quantity_raw, cost_raw)):
                continue
            if not product_id_raw:
                line_errors.append(f"Line {row_number}: choose a product.")
                continue

            try:
                product_id = product_id_field.clean(product_id_raw)
                quantity = quantity_field.clean(quantity_raw)
                unit_cost = unit_cost_field.clean(cost_raw or "0")
            except ValidationError as exc:
                line_errors.append(f"Line {row_number}: {exc.messages[0]}")
                continue

            product = products.filter(pk=product_id).first()
            if product is None:
                line_errors.append(f"Line {row_number}: choose an active product.")
                continue
            lines.append({
                "product": product,
                "quantity": quantity,
                "unit_cost": unit_cost,
            })

        if line_errors:
            for line_error in line_errors:
                messages.error(request, line_error)
            return render(request, "webui/simple_purchase_order_form.html", {
                "form": form,
                "products": products,
            })

        with transaction.atomic():
            po = form.save(commit=False)
            po.created_by = request.user
            po.status = PurchaseOrder.STATUS_DRAFT
            po.save()
            PurchaseOrderLine.objects.bulk_create([
                PurchaseOrderLine(
                    purchase_order=po,
                    product=line["product"],
                    quantity=line["quantity"],
                    unit_cost=line["unit_cost"],
                )
                for line in lines
            ])

        if not lines:
            messages.warning(
                request,
                f"PO {po.po_number} saved, but no lines were added. Edit to add products.",
            )
        else:
            messages.success(
                request,
                f"Purchase Order {po.po_number} created with {len(lines)} line(s).",
            )
        return redirect("webui:simple_purchase_orders")

    return render(request, "webui/simple_purchase_order_form.html", {
        "form": form,
        "products": products,
    })


@login_required
def simple_supplier_invoices(request):
    invoices = SupplierInvoice.objects.select_related(
        "supplier", "grn"
    ).order_by("-invoice_date")[:200]
    return render(request, "webui/simple_supplier_invoices.html", {
        "invoices": invoices,
    })


@login_required
def simple_supplier_invoice_create(request):
    form = SimpleSupplierInvoiceForm(request.POST or None)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).order_by("name")

    if request.method == "POST" and form.is_valid():
        descriptions = request.POST.getlist("line_desc[]")
        product_ids = request.POST.getlist("line_product[]")
        quantities = request.POST.getlist("line_quantity[]")
        unit_costs = request.POST.getlist("line_unit_cost[]")
        if len({len(descriptions), len(product_ids), len(quantities), len(unit_costs)}) != 1:
            messages.error(request, "Each invoice line must include all its fields.")
            return render(request, "webui/simple_supplier_invoice_form.html", {
                "form": form,
                "products": products,
            })

        description_field = forms.CharField(max_length=250, required=False)
        product_id_field = forms.IntegerField(min_value=1)
        quantity_field = forms.DecimalField(
            max_digits=18,
            decimal_places=3,
            min_value=Decimal("0.001"),
        )
        unit_cost_field = forms.DecimalField(
            max_digits=18,
            decimal_places=6,
            min_value=Decimal("0"),
        )
        lines = []
        line_errors = []

        for row_number, (description_raw, product_id_raw, quantity_raw, cost_raw) in enumerate(
            zip(descriptions, product_ids, quantities, unit_costs),
            start=1,
        ):
            description_raw = description_raw.strip()
            product_id_raw = product_id_raw.strip()
            quantity_raw = quantity_raw.strip()
            cost_raw = cost_raw.strip()
            if not any((description_raw, product_id_raw, quantity_raw, cost_raw)):
                continue

            try:
                description = description_field.clean(description_raw)
                product_id = (
                    product_id_field.clean(product_id_raw)
                    if product_id_raw else None
                )
                quantity = quantity_field.clean(quantity_raw)
                unit_cost = unit_cost_field.clean(cost_raw or "0")
            except ValidationError as exc:
                line_errors.append(f"Line {row_number}: {exc.messages[0]}")
                continue

            product = None
            if product_id is not None:
                product = products.filter(pk=product_id).first()
                if product is None:
                    line_errors.append(
                        f"Line {row_number}: choose an active product."
                    )
                    continue
            if not description and not product:
                line_errors.append(
                    f"Line {row_number}: enter a description or choose a product."
                )
                continue

            lines.append({
                "description": description or product.name,
                "product": product,
                "quantity": quantity,
                "unit_cost": unit_cost,
            })

        if line_errors:
            for line_error in line_errors:
                messages.error(request, line_error)
            return render(request, "webui/simple_supplier_invoice_form.html", {
                "form": form,
                "products": products,
            })

        with transaction.atomic():
            invoice = form.save()
            SupplierInvoiceLine.objects.bulk_create([
                SupplierInvoiceLine(
                    invoice=invoice,
                    description=line["description"],
                    product=line["product"],
                    quantity=line["quantity"],
                    unit_cost=line["unit_cost"],
                    line_total=(line["quantity"] * line["unit_cost"]).quantize(
                        Decimal("0.01")
                    ),
                )
                for line in lines
            ])
        messages.success(
            request,
            f"Supplier Invoice {invoice.invoice_number} saved with {len(lines)} line(s).",
        )
        return redirect("webui:simple_supplier_invoices")
    return render(request, "webui/simple_supplier_invoice_form.html", {
        "form": form,
        "products": products,
    })


@login_required
def simple_supplier_payment_create(request):
    form = SimpleSupplierPaymentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            record_supplier_payment(
                supplier=data["supplier"],
                amount=data["amount"],
                method=data["method"],
                reference=data.get("reference", ""),
                payment_date=data["payment_date"],
                notes=data.get("notes", ""),
                user=request.user,
            )
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Supplier payment recorded.")
            return redirect("webui:simple_supplier_invoices")
    return render(request, "webui/simple_supplier_payment_form.html", {
        "form": form,
    })


@login_required
def simple_purchase_returns(request):
    returns = PurchaseReturn.objects.select_related(
        "supplier", "grn"
    ).order_by("-created_at")[:200]
    return render(request, "webui/simple_purchase_returns.html", {
        "returns": returns,
    })


@login_required
def simple_purchase_return_create(request):
    form = SimplePurchaseReturnForm(request.POST or None)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).order_by("name")

    if request.method == "POST" and form.is_valid():
        product_ids = request.POST.getlist("line_product[]")
        quantities = request.POST.getlist("line_quantity[]")
        unit_costs = request.POST.getlist("line_unit_cost[]")
        if len({len(product_ids), len(quantities), len(unit_costs)}) != 1:
            messages.error(request, "Each return line must include a product, quantity, and cost.")
            return render(request, "webui/simple_purchase_return_form.html", {
                "form": form,
                "products": products,
            })

        product_id_field = forms.IntegerField(min_value=1)
        quantity_field = forms.DecimalField(
            max_digits=18,
            decimal_places=3,
            min_value=Decimal("0.001"),
        )
        unit_cost_field = forms.DecimalField(
            max_digits=18,
            decimal_places=6,
            min_value=Decimal("0"),
        )
        lines = []
        line_errors = []

        for row_number, (product_id_raw, quantity_raw, cost_raw) in enumerate(
            zip(product_ids, quantities, unit_costs),
            start=1,
        ):
            if not any((product_id_raw.strip(), quantity_raw.strip(), cost_raw.strip())):
                continue
            try:
                product_id = product_id_field.clean(product_id_raw)
                quantity = quantity_field.clean(quantity_raw)
                unit_cost = unit_cost_field.clean(cost_raw or "0")
            except ValidationError as exc:
                line_errors.append(f"Line {row_number}: {exc.messages[0]}")
                continue

            product = products.filter(pk=product_id).first()
            if product is None:
                line_errors.append(f"Line {row_number}: choose an active product.")
                continue
            lines.append({
                "product": product,
                "quantity": quantity,
                "unit_cost": unit_cost,
            })

        for line_error in line_errors:
            messages.error(request, line_error)
        if line_errors:
            return render(request, "webui/simple_purchase_return_form.html", {
                "form": form,
                "products": products,
            })

        if not lines:
            messages.error(request, "Add at least one product line to process the return.")
            return render(request, "webui/simple_purchase_return_form.html", {
                "form": form,
                "products": products,
            })

        try:
            with transaction.atomic():
                purchase_return = form.save(commit=False)
                purchase_return.processed_by = request.user
                purchase_return.save()
                PurchaseReturnLine.objects.bulk_create([
                    PurchaseReturnLine(
                        purchase_return=purchase_return,
                        product=line["product"],
                        quantity=line["quantity"],
                        unit_cost=line["unit_cost"],
                    )
                    for line in lines
                ])
                process_purchase_return(purchase_return, user=request.user)
        except (InsufficientStockError, ValueError) as exc:
            messages.error(request, str(exc))
        except IntegrityError:
            messages.error(request, "The purchase return could not be saved because of a data conflict.")
        else:
            messages.success(
                request,
                f"Purchase return {purchase_return.return_number} processed.",
            )
            return redirect("webui:simple_purchase_returns")

    return render(request, "webui/simple_purchase_return_form.html", {
        "form": form,
        "products": products,
    })


@login_required
def supplier_invoice_print(request, pk):
    invoice = get_object_or_404(
        SupplierInvoice.objects.select_related(
            "supplier", "grn"
        ).prefetch_related("lines__product"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_supplier_invoice.html", {
        "inv": invoice,
        "biz": biz,
    })


@login_required
def supplier_payment_print(request, pk):
    payment = get_object_or_404(
        SupplierPayment.objects.select_related("supplier"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_payment_voucher.html", {
        "payment": payment,
        "biz": biz,
    })


@login_required
def purchase_return_print(request, pk):
    purchase_return = get_object_or_404(
        PurchaseReturn.objects.select_related(
            "supplier", "grn"
        ).prefetch_related("lines__product"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_purchase_return.html", {
        "ret": purchase_return,
        "biz": biz,
    })


@login_required
def simple_sale_returns(request):
    returns = SaleReturn.objects.select_related(
        "original_sale", "processed_by"
    ).order_by("-created_at")[:200]
    return render(request, "webui/simple_sale_returns.html", {
        "returns": returns,
    })


@login_required
def simple_sale_return_create(request):
    form = SimpleSaleReturnForm(request.POST or None)
    sale_id = (
        request.POST.get("sale")
        if request.method == "POST"
        else request.GET.get("sale")
    )
    sale = Sale.objects.filter(pk=sale_id).first() if sale_id else None

    if request.method == "POST" and form.is_valid() and sale:
        sale_line_ids = request.POST.getlist("return_line_id[]")
        quantities = request.POST.getlist("return_quantity[]")
        restocks = request.POST.getlist("return_restock[]")
        lines_payload = []
        line_errors = []

        for index, sale_line_id in enumerate(sale_line_ids):
            if not sale_line_id:
                continue
            sale_line = SaleLine.objects.filter(
                pk=sale_line_id,
                sale=sale,
            ).first()
            if not sale_line:
                line_errors.append("One selected return line is invalid.")
                continue
            try:
                quantity = forms.DecimalField(
                    max_digits=18,
                    decimal_places=3,
                    min_value=Decimal("0.001"),
                ).clean(
                    quantities[index] if index < len(quantities) else "0"
                )
            except ValidationError as exc:
                line_errors.append(f"Line {index + 1}: {exc.messages[0]}")
                continue
            if quantity <= 0:
                continue
            returned_quantity = sum(
                (
                    line.quantity
                    for line in sale_line.return_lines.all()
                ),
                Decimal("0"),
            )
            if returned_quantity + quantity > sale_line.quantity:
                line_errors.append(
                    f"Line {index + 1}: return quantity exceeds the quantity sold."
                )
                continue
            restock = (
                restocks[index].lower() in ("1", "true", "on", "yes")
                if index < len(restocks)
                else True
            )
            lines_payload.append({
                "sale_line": sale_line,
                "quantity": quantity,
                "restock": restock,
            })

        if line_errors:
            for line_error in line_errors:
                messages.error(request, line_error)
        elif not lines_payload:
            messages.error(request, "Please enter at least one quantity to return.")
        else:
            try:
                sale_return = process_sale_return(
                    original_sale=sale,
                    lines=lines_payload,
                    reason=form.cleaned_data["reason"],
                    refund_method=form.cleaned_data["refund_method"],
                    user=request.user,
                )
            except (ValueError, IntegrityError) as exc:
                messages.error(request, str(exc))
            else:
                messages.success(
                    request,
                    f"Return {sale_return.return_number} processed.",
                )
                return redirect(
                    "webui:sale_return_print",
                    pk=sale_return.pk,
                )

    return render(request, "webui/simple_sale_return_form.html", {
        "form": form,
        "sale": sale,
    })


@login_required
def sale_return_print(request, pk):
    sale_return = get_object_or_404(
        SaleReturn.objects.select_related(
            "original_sale", "processed_by"
        ).prefetch_related("lines__original_sale_line__product"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    receipt = ReceiptSettings.get_solo()
    return render(request, "webui/print_credit_note.html", {
        "ret": sale_return,
        "biz": biz,
        "receipt": receipt,
    })


@login_required
def simple_quotations(request):
    quotations = Quotation.objects.select_related(
        "customer", "branch"
    ).order_by("-created_at")[:200]
    return render(request, "webui/simple_quotations.html", {
        "quotations": quotations,
    })


@login_required
def simple_quotation_create(request):
    form = SimpleQuotationForm(request.POST or None)
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).order_by("name")

    if request.method == "POST" and form.is_valid():
        product_ids = request.POST.getlist("line_product[]")
        quantities = request.POST.getlist("line_quantity[]")
        prices = request.POST.getlist("line_price[]")
        taxes = request.POST.getlist("line_tax[]")
        line_values = (product_ids, quantities, prices, taxes)
        if len({len(values) for values in line_values}) != 1:
            messages.error(request, "Each quotation line must include all fields.")
            return render(request, "webui/simple_quotation_form.html", {
                "form": form,
                "products": products,
            })

        lines = []
        line_errors = []
        for row_number, (product_id, quantity_text, price_text, tax_text) in enumerate(
            zip(product_ids, quantities, prices, taxes),
            start=1,
        ):
            if not any((product_id.strip(), quantity_text.strip(), price_text.strip(), tax_text.strip())):
                continue
            if not product_id.strip():
                line_errors.append(f"Line {row_number}: choose a product.")
                continue
            try:
                product_id_value = forms.IntegerField(min_value=1).clean(product_id)
                quantity = forms.DecimalField(
                    max_digits=18,
                    decimal_places=3,
                    min_value=Decimal("0.001"),
                ).clean(quantity_text)
                price = forms.DecimalField(
                    max_digits=18,
                    decimal_places=2,
                    min_value=Decimal("0"),
                ).clean(price_text)
                tax_rate = forms.DecimalField(
                    max_digits=5,
                    decimal_places=2,
                    min_value=Decimal("0"),
                ).clean(tax_text or "0")
            except ValidationError as exc:
                line_errors.append(f"Line {row_number}: {exc.messages[0]}")
                continue
            product = products.filter(pk=product_id_value).first()
            if not product:
                line_errors.append(
                    f"Line {row_number}: choose an active product."
                )
                continue
            gross = quantity * price
            tax_amount = gross * tax_rate / Decimal("100")
            lines.append({
                "product": product,
                "quantity": quantity,
                "unit_price": price,
                "tax_rate": tax_rate,
                "tax_amount": tax_amount,
                "line_total": gross + tax_amount,
            })

        if line_errors:
            for line_error in line_errors:
                messages.error(request, line_error)
            return render(request, "webui/simple_quotation_form.html", {
                "form": form,
                "products": products,
            })
        if not lines:
            messages.error(request, "Add at least one quotation line.")
            return render(request, "webui/simple_quotation_form.html", {
                "form": form,
                "products": products,
            })

        with transaction.atomic():
            quote = form.save(commit=False)
            quote.created_by = request.user
            if not quote.quote_number:
                today = timezone.localdate().strftime("%Y%m%d")
                last = Quotation.objects.filter(
                    quote_number__startswith=f"QT{today}-"
                ).aggregate(m=Max("quote_number"))["m"]
                seq = int(last.split("-")[-1]) + 1 if last else 1
                quote.quote_number = f"QT{today}-{seq:05d}"
            quote.save()
            subtotal = sum(
                (line["quantity"] * line["unit_price"] for line in lines),
                Decimal("0"),
            )
            tax_total = sum(
                (line["tax_amount"] for line in lines),
                Decimal("0"),
            )
            total = sum(
                (line["line_total"] for line in lines),
                Decimal("0"),
            )
            QuotationLine.objects.bulk_create([
                QuotationLine(
                    quotation=quote,
                    product=line["product"],
                    description=line["product"].name,
                    quantity=line["quantity"],
                    unit_price=line["unit_price"],
                    tax_rate=line["tax_rate"],
                    tax_amount=line["tax_amount"],
                    line_total=line["line_total"],
                )
                for line in lines
            ])
            quote.subtotal = subtotal
            quote.tax_total = tax_total
            quote.total = total
            quote.save(update_fields=["subtotal", "tax_total", "total"])

        messages.success(request, f"Quotation {quote.quote_number} saved.")
        return redirect("webui:simple_quotations")

    return render(request, "webui/simple_quotation_form.html", {
        "form": form,
        "products": products,
    })


@login_required
def quotation_print(request, pk):
    quote = get_object_or_404(
        Quotation.objects.select_related(
            "customer", "branch"
        ).prefetch_related("lines__product"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_quotation.html", {
        "quote": quote,
        "biz": biz,
    })


@login_required
def simple_cash_shifts(request):
    shifts = CashReconciliation.objects.select_related(
        "branch", "cashier"
    ).order_by("-shift_end")[:50]
    return render(request, "webui/simple_cash_shifts.html", {
        "shifts": shifts,
    })


@login_required
def simple_cash_shift_create(request):
    form = SimpleCashShiftForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            reconciliation = finalise_cash_reconciliation(
                branch=data["branch"],
                cashier=request.user,
                shift_start=data["shift_start"],
                opening_float=data["opening_float"],
                counted_cash=data["counted_cash"],
                notes=data["notes"],
            )
        except (ValueError, IntegrityError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Cash shift summary saved.")
            return redirect(
                "webui:cash_shift_print",
                pk=reconciliation.pk,
            )
    return render(request, "webui/simple_cash_shift_form.html", {
        "form": form,
    })


@login_required
def cash_shift_print(request, pk):
    reconciliation = get_object_or_404(
        CashReconciliation.objects.select_related("branch", "cashier"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    receipt = ReceiptSettings.get_solo()
    return render(request, "webui/print_cash_shift.html", {
        "rec": reconciliation,
        "biz": biz,
        "receipt": receipt,
    })


@login_required
@require_POST
def post_sale_to_ledger(request, pk):
    sale = get_object_or_404(Sale, pk=pk)
    from apps.accounting.services import post_sale_journal

    entry, error = post_sale_journal(
        sale,
        BusinessSettings.get_solo(),
        user=request.user,
    )
    if entry:
        messages.success(
            request,
            f"Sale {sale.sale_number} posted to ledger ({entry.entry_number}).",
        )
    elif error == "already_posted":
        messages.info(request, f"Sale {sale.sale_number} is already posted.")
    else:
        messages.error(request, f"Could not post sale: {error}")
    return redirect("webui:list", slug="sales")


@login_required
@require_POST
def post_grn_to_ledger(request, pk):
    grn = get_object_or_404(GoodsReceivedNote, pk=pk)
    from apps.accounting.services import post_grn_journal

    entry, error = post_grn_journal(
        grn,
        BusinessSettings.get_solo(),
        user=request.user,
    )
    if entry:
        messages.success(
            request,
            f"GRN {grn.grn_number} posted to ledger ({entry.entry_number}).",
        )
    elif error == "already_posted":
        messages.info(request, f"GRN {grn.grn_number} is already posted.")
    else:
        messages.error(request, f"Could not post GRN: {error}")
    return redirect("webui:simple_grns")


def _default_range(request):
    today = timezone.localdate()
    start_str = request.GET.get("from")
    end_str = request.GET.get("to")
    start = parse_date(start_str) if start_str else today - timedelta(days=30)
    end = parse_date(end_str) if end_str else today
    return start or today - timedelta(days=30), end or today


@login_required
def reports_home(request):
    return render(request, "webui/reports_home.html")


@login_required
def journal_entry_detail(request, pk):
    entry = get_object_or_404(
        JournalEntry.objects.select_related("branch", "created_by", "reversal_of")
        .prefetch_related("lines__account"),
        pk=pk,
    )
    return render(request, "webui/journal_entry_detail.html", {"entry": entry})


@login_required
def journal_entry_print(request, pk):
    entry = get_object_or_404(
        JournalEntry.objects.select_related("branch", "created_by")
        .prefetch_related("lines__account"),
        pk=pk,
    )
    biz = BusinessSettings.get_solo()
    return render(request, "webui/print_journal_entry.html", {"entry": entry, "biz": biz})


@login_required
def report_profit_loss(request):
    start, end = _default_range(request)
    data = report_services.profit_and_loss(start, end)
    return render(request, "webui/report_profit_loss.html", {
        "data": data, "from_date": start, "to_date": end,
    })


@login_required
def report_trial_balance(request):
    start, end = _default_range(request)
    data = report_services.trial_balance(start, end)
    return render(request, "webui/report_trial_balance.html", {
        "data": data, "from_date": start, "to_date": end,
    })


@login_required
def report_balance_sheet(request):
    end_str = request.GET.get("to")
    as_of = parse_date(end_str) if end_str else timezone.localdate()
    as_of = as_of or timezone.localdate()
    data = report_services.balance_sheet(as_of)
    return render(request, "webui/report_balance_sheet.html", {
        "data": data, "as_of": as_of,
    })


@login_required
def report_cash_summary(request):
    start, end = _default_range(request)
    data = report_services.cash_summary(start, end)
    return render(request, "webui/report_cash_summary.html", {
        "data": data, "from_date": start, "to_date": end,
    })


@login_required
def report_customer_balances(request):
    rows = report_services.customer_balances()
    return render(request, "webui/report_customer_balances.html", {"rows": rows})


@login_required
def report_supplier_balances(request):
    rows = report_services.supplier_balances()
    return render(request, "webui/report_supplier_balances.html", {"rows": rows})


@login_required
def report_sales_summary(request):
    start, end = _default_range(request)
    data = report_services.sales_summary(start, end)
    return render(request, "webui/report_sales_summary.html", {
        "data": data, "from_date": start, "to_date": end,
    })


@login_required
def report_stock_valuation(request):
    data = report_services.stock_valuation()
    return render(request, "webui/report_stock_valuation.html", {"data": data})


@login_required
def report_expiry(request):
    try:
        days = int(request.GET.get("days") or 90)
    except (TypeError, ValueError):
        days = 90
    batches = report_services.expiry_report(days)
    return render(request, "webui/report_expiry.html", {
        "batches": batches,
        "days": days,
    })


@login_required
def report_reorder(request):
    products = report_services.reorder_report()
    return render(request, "webui/report_reorder.html", {"products": products})


@login_required
def download_customer_template(request):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(io_services.CUSTOMER_IMPORT_HEADERS)
    writer.writerow([
        "John Moyo", "retail", "0771234567", "john@example.com",
        "Zvimba", "500", "WH01", "yes",
    ])
    response = HttpResponse(output.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="customers_template.csv"'
    return response


@login_required
def import_customers_preview(request):
    if request.method != "POST" or not request.FILES.get("file"):
        messages.error(request, "Please choose a file.")
        return redirect("webui:import_export_home")
    try:
        rows = io_services.read_uploaded_rows(request.FILES["file"])
    except Exception as exc:
        messages.error(request, f"Could not read file: {exc}")
        return redirect("webui:import_export_home")

    valid, errors = io_services.validate_customer_rows(rows)
    request.session["pending_customer_import"] = [
        {
            "name": row["name"],
            "customer_type": row["customer_type"],
            "phone": row["phone"],
            "email": row["email"],
            "address": row["address"],
            "credit_limit": str(row["credit_limit"]),
            "branch_pk": row["branch"].pk if row["branch"] else None,
            "is_active": row["is_active"],
        }
        for row in valid
    ]
    return render(request, "webui/customer_import_preview.html", {
        "valid_rows": valid,
        "valid_count": len(valid),
        "errors": errors,
        "error_count": len(errors),
    })


@login_required
def import_customers_confirm(request):
    if request.method != "POST":
        return redirect("webui:import_export_home")
    pending = request.session.get("pending_customer_import") or []
    if not pending:
        messages.warning(request, "Nothing to import.")
        return redirect("webui:import_export_home")

    from apps.core.models import Branch

    hydrated = []
    for row in pending:
        branch = Branch.objects.filter(pk=row["branch_pk"]).first() if row["branch_pk"] else None
        hydrated.append({
            "name": row["name"],
            "customer_type": row["customer_type"],
            "phone": row["phone"],
            "email": row["email"],
            "address": row["address"],
            "credit_limit": Decimal(row["credit_limit"]),
            "branch": branch,
            "is_active": row["is_active"],
        })
    created, updated = io_services.import_customer_rows(hydrated)
    request.session.pop("pending_customer_import", None)
    messages.success(request, f"Customers import: {created} created, {updated} updated.")
    return redirect("webui:simple_customers")


@login_required
def download_supplier_template(request):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(io_services.SUPPLIER_IMPORT_HEADERS)
    writer.writerow([
        "Seed Co", "Tendai", "0771234567", "sales@seedco.co.zw",
        "Harare", "123456", "30", "yes",
    ])
    response = HttpResponse(output.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="suppliers_template.csv"'
    return response


@login_required
def import_suppliers_preview(request):
    if request.method != "POST" or not request.FILES.get("file"):
        messages.error(request, "Please choose a file.")
        return redirect("webui:import_export_home")
    try:
        rows = io_services.read_uploaded_rows(request.FILES["file"])
    except Exception as exc:
        messages.error(request, f"Could not read file: {exc}")
        return redirect("webui:import_export_home")

    valid, errors = io_services.validate_supplier_rows(rows)
    keys = (
        "name", "contact_person", "phone", "email", "address",
        "tax_number", "payment_terms_days", "is_active",
    )
    request.session["pending_supplier_import"] = [
        {key: row[key] for key in keys}
        for row in valid
    ]
    return render(request, "webui/supplier_import_preview.html", {
        "valid_rows": valid,
        "valid_count": len(valid),
        "errors": errors,
        "error_count": len(errors),
    })


@login_required
def import_suppliers_confirm(request):
    if request.method != "POST":
        return redirect("webui:import_export_home")
    pending = request.session.get("pending_supplier_import") or []
    if not pending:
        messages.warning(request, "Nothing to import.")
        return redirect("webui:import_export_home")
    created = io_services.import_supplier_rows(pending)
    request.session.pop("pending_supplier_import", None)
    messages.success(request, f"Suppliers import: {created} created.")
    return redirect("webui:simple_suppliers")


@login_required
def export_journal_csv_view(request):
    csv_data = io_services.export_journal_entries_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="journal_entries.csv"'
    return response


@login_required
def export_purchases_csv_view(request):
    csv_data = io_services.export_purchases_csv()
    response = HttpResponse(csv_data, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="purchases.csv"'
    return response


@login_required
def backup_center(request):
    import subprocess
    from pathlib import Path
    from django.utils import timezone

    backup_dir = Path(settings.BASE_DIR) / "backups"
    backup_dir.mkdir(exist_ok=True)
    backup_files = sorted(
        backup_dir.glob("*.zip"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    if request.method == "POST":
        script = Path(settings.BASE_DIR) / "scripts" / "backup.ps1"
        try:
            result = subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                messages.success(request, "Backup created successfully.")
            else:
                messages.error(request, f"Backup failed: {result.stderr or result.stdout}")
        except Exception as exc:
            messages.error(request, f"Backup error: {exc}")
        return redirect("webui:backup_center")

    backups = []
    for path in backup_files[:10]:
        stat = path.stat()
        backups.append({
            "name": path.name,
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(
                stat.st_mtime,
                tz=timezone.get_current_timezone(),
            ),
        })
    return render(request, "webui/backup_center.html", {"backups": backups})


@role_in("Administrator", "Business Owner", "Manager")
def simple_users(request):
    from apps.accounts.models import User

    users = User.objects.prefetch_related("groups").select_related(
        "default_branch"
    ).order_by("email")
    return render(request, "webui/simple_users.html", {"users": users})


@role_in("Administrator", "Business Owner", "Manager")
def simple_user_create(request):
    form = SimpleUserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"User {user.email} created.")
        return redirect("webui:simple_users")
    return render(request, "webui/simple_user_form.html", {
        "form": form,
        "is_edit": False,
    })


@role_in("Administrator", "Business Owner", "Manager")
def simple_user_edit(request, pk):
    from apps.accounts.models import User

    user_obj = get_object_or_404(User, pk=pk)
    form = SimpleUserEditForm(request.POST or None, instance=user_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"User {user_obj.email} updated.")
        return redirect("webui:simple_users")
    return render(request, "webui/simple_user_form.html", {
        "form": form,
        "user_obj": user_obj,
        "is_edit": True,
    })


@role_in("Administrator", "Business Owner", "Manager")
def sync_status(request):
    from apps.sync.models import Device, SyncBatch, SyncItem

    batches = SyncBatch.objects.select_related(
        "device", "user", "branch"
    ).order_by("-started_at")[:50]
    failed_items = SyncItem.objects.filter(
        status__in=[SyncItem.STATUS_REJECTED, SyncItem.STATUS_CONFLICT]
    ).select_related("sale", "batch").order_by("-created_at")[:50]
    devices = Device.objects.select_related(
        "branch", "user"
    ).order_by("-last_seen")[:30]
    return render(request, "webui/sync_status.html", {
        "batches": batches,
        "failed_items": failed_items,
        "devices": devices,
    })


@login_required
def global_search(request):
    """
    Return grouped JSON results for pages, reports, products, customers,
    sales, suppliers, and goods received notes.
    """
    query = (request.GET.get("q") or "").strip()
    if not query:
        return JsonResponse({
            "pages": [],
            "products": [],
            "customers": [],
            "sales": [],
            "suppliers": [],
            "grns": [],
        })

    pages_catalog = [
        ("Today", "Dashboard / Overview", "/dashboard/today/", "today dashboard home"),
        ("Executive Dashboard", "Overview", "/dashboard/", "kpi sales dashboard"),
        ("Sell (POS)", "Sales & POS", "/pos/", "point of sale checkout sell"),
        ("Sales History", "Sales & POS", "/manage/sales/", "sales list invoices"),
        ("Sales Returns", "Sales & POS", "/manage/shop/sale-returns/", "returns refund credit note"),
        ("Quotations", "Sales & POS", "/manage/shop/quotations/", "quote quotations"),
        ("Cash Shifts", "Sales & POS", "/manage/shop/cash-shifts/", "cash drawer shift summary"),
        ("Products", "Inventory & Stock", "/manage/shop/products/", "products items inventory catalogue"),
        ("Stock Management", "Inventory & Stock", "/manage/shop/stock/", "stock hub add remove damage"),
        ("Add Stock", "Inventory & Stock", "/manage/shop/add-stock/", "receive stock add stock"),
        ("Remove / Damage Stock", "Inventory & Stock", "/manage/shop/stock/remove/", "damage expired remove"),
        ("Stock History", "Inventory & Stock", "/manage/stock-movements/", "stock ledger movements"),
        ("Stock Batches", "Inventory & Stock", "/manage/stock-batches/", "batches expiry lot"),
        ("Stock Transfers", "Inventory & Stock", "/manage/stock-transfers/", "transfer branch warehouse"),
        ("Stock Counts", "Inventory & Stock", "/manage/stock-counts/", "stock count variance"),
        ("Suppliers", "Purchasing", "/manage/shop/suppliers/", "suppliers vendors"),
        ("Purchase Orders", "Purchasing", "/manage/shop/purchase-orders/", "purchase order po"),
        ("Receive Goods (GRNs)", "Purchasing", "/manage/shop/grns/", "grn purchase receipt goods received"),
        ("Receive Goods (New)", "Purchasing", "/manage/shop/receive-goods/", "create grn receive goods"),
        ("Supplier Invoices", "Purchasing", "/manage/shop/supplier-invoices/", "supplier invoice bill"),
        ("Record Supplier Payment", "Purchasing", "/manage/shop/supplier-payments/add/", "supplier payment voucher"),
        ("Purchase Returns", "Purchasing", "/manage/shop/purchase-returns/", "purchase return debit note"),
        ("Customers", "Customers", "/manage/shop/customers/", "customers clients"),
        ("Expenses", "Accounting & Finance", "/manage/shop/expenses/", "expenses cost spend"),
        ("Chart of Accounts", "Accounting & Finance", "/manage/accounts/", "chart of accounts coa"),
        ("Journal Ledger", "Accounting & Finance", "/manage/journal-entries/", "journal ledger double entry"),
        ("All Reports", "Reports", "/manage/shop/reports/", "reports home"),
        ("Profit & Loss", "Reports", "/manage/shop/reports/profit-loss/", "profit and loss income expenses"),
        ("Trial Balance", "Reports", "/manage/shop/reports/trial-balance/", "trial balance"),
        ("Balance Sheet", "Reports", "/manage/shop/reports/balance-sheet/", "balance sheet assets liabilities equity"),
        ("Cash Summary", "Reports", "/manage/shop/reports/cash-summary/", "cash flow summary"),
        ("Customer Balances", "Reports", "/manage/shop/reports/customer-balances/", "receivables customer balances debt"),
        ("Supplier Balances", "Reports", "/manage/shop/reports/supplier-balances/", "payables supplier balances"),
        ("Sales Summary", "Reports", "/manage/shop/reports/sales-summary/", "sales report products cashier"),
        ("Stock Valuation", "Reports", "/manage/shop/reports/stock-valuation/", "stock value inventory valuation"),
        ("Expiry Report", "Reports", "/manage/shop/reports/expiry/", "expiry expiring soon batches"),
        ("Reorder Report", "Reports", "/manage/shop/reports/reorder/", "reorder low stock"),
        ("Business Settings", "Settings & System", "/manage/business-settings/", "business settings company"),
        ("Receipt Designer", "Settings & System", "/manage/shop/receipt-designer/", "receipt designer print layout"),
        ("Import / Export", "Settings & System", "/manage/shop/import-export/", "import export csv excel"),
        ("Backup Center", "Settings & System", "/manage/shop/backup/", "backup restore zip"),
        ("Branches", "Master Data", "/manage/branches/", "branches shops"),
        ("Warehouses", "Master Data", "/manage/warehouses/", "warehouses stores"),
        ("Categories", "Master Data", "/manage/categories/", "categories product groups"),
        ("Units of Measure", "Master Data", "/manage/shop/units/", "units uom kg bag litre"),
    ]
    if request.user.is_staff or request.user.is_superuser:
        pages_catalog += [
            ("Users & Roles", "Administration", "/manage/shop/users/", "users staff roles permissions"),
            ("Sync Status", "Administration", "/manage/shop/sync/", "sync offline devices batches"),
            ("Django Admin", "Administration", "/admin/", "admin advanced"),
        ]

    needle = query.lower()
    pages = [
        {"title": title, "section": section, "url": url}
        for title, section, url, keywords in pages_catalog
        if needle in f"{title} {section} {keywords}".lower()
    ]

    from apps.inventory.models import Product
    from apps.customers.models import Customer
    from apps.sales.models import Sale
    from apps.purchasing.models import Supplier, GoodsReceivedNote

    products = Product.objects.filter(
        Q(name__icontains=query)
        | Q(sku__icontains=query)
        | Q(barcode__icontains=query)
    ).select_related("unit")[:8]
    customers = Customer.objects.filter(
        Q(name__icontains=query)
        | Q(phone__icontains=query)
        | Q(email__icontains=query)
    )[:8]
    sales = Sale.objects.filter(
        Q(sale_number__icontains=query)
        | Q(customer__name__icontains=query)
    ).select_related("customer")[:8]
    suppliers = Supplier.objects.filter(
        Q(name__icontains=query) | Q(phone__icontains=query)
    )[:8]
    grns = GoodsReceivedNote.objects.filter(
        Q(grn_number__icontains=query)
        | Q(supplier__name__icontains=query)
    ).select_related("supplier")[:8]

    return JsonResponse({
        "pages": pages,
        "products": [
            {
                "title": product.name,
                "subtitle": (
                    f"{product.sku} · stock {product.stock_on_hand} "
                    f"{product.unit.code if product.unit_id else ''}"
                ).strip(),
                "url": f"/manage/shop/products/{product.pk}/edit/",
            }
            for product in products
        ],
        "customers": [
            {
                "title": customer.name,
                "subtitle": customer.phone or "",
                "url": f"/manage/shop/customers/{customer.pk}/edit/",
            }
            for customer in customers
        ],
        "sales": [
            {
                "title": sale.sale_number,
                "subtitle": f"{sale.customer.name if sale.customer else 'Walk-in'} · {sale.total}",
                "url": f"/manage/sales/{sale.pk}/edit/",
            }
            for sale in sales
        ],
        "suppliers": [
            {
                "title": supplier.name,
                "subtitle": supplier.phone or "",
                "url": f"/manage/shop/suppliers/{supplier.pk}/edit/",
            }
            for supplier in suppliers
        ],
        "grns": [
            {
                "title": grn.grn_number,
                "subtitle": grn.supplier.name if grn.supplier else "",
                "url": f"/manage/shop/print/grn/{grn.pk}/",
            }
            for grn in grns
        ],
    })
