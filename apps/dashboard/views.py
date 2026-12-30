from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import F, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.core.models import Branch
from apps.inventory.models import Product
from apps.purchasing.models import SupplierInvoice
from apps.sales.models import Sale, SalePayment


@login_required
def dashboard_home(request):
    branches = Branch.objects.filter(is_active=True)
    selected_branch_id = request.GET.get("branch") or ""
    branch = branches.filter(pk=selected_branch_id).first() if selected_branch_id else getattr(request.user, "default_branch", None)
    branch_id = branch.pk if branch else None

    today = timezone.localdate()
    days = int(request.GET.get("days") or 7)
    start_date = today - timedelta(days=days - 1)

    sales_qs = Sale.objects.filter(
        status__in=[Sale.STATUS_COMPLETED, Sale.STATUS_PARTIAL_REFUND]
    )
    if branch_id:
        sales_qs = sales_qs.filter(branch_id=branch_id)

    today_sales_qs = sales_qs.filter(created_at__date=today)
    period_sales_qs = sales_qs.filter(created_at__date__gte=start_date)

    today_sales = today_sales_qs.aggregate(t=Sum("total"))["t"] or Decimal("0.00")
    today_count = today_sales_qs.count()
    period_sales = period_sales_qs.aggregate(t=Sum("total"))["t"] or Decimal("0.00")
    period_count = period_sales_qs.count()

    line_profit = Decimal("0.00")
    for s in period_sales_qs.prefetch_related("lines"):
        for l in s.lines.all():
            line_profit += (l.line_total - (l.unit_cost * l.quantity))

    inventory_value = Decimal("0.00")
    for p in Product.objects.all():
        inventory_value += p.stock_on_hand * p.purchase_price

    low_stock = Product.objects.filter(
        stock_on_hand__gt=0, stock_on_hand__lte=F("reorder_level")
    )[:10]
    out_of_stock = Product.objects.filter(stock_on_hand__lte=0)[:10]

    recent_sales = sales_qs.select_related("cashier", "customer")[:8]

    customer_balance = Decimal("0.00")
    credit_sales = Sale.objects.filter(sale_type=Sale.TYPE_CREDIT)
    if branch_id:
        credit_sales = credit_sales.filter(branch_id=branch_id)
    for cs in credit_sales:
        customer_balance += max(Decimal("0.00"), cs.total - cs.paid_total)

    supplier_balance = SupplierInvoice.objects.aggregate(
        bal=Sum(F("total") - F("paid_amount"))
    )["bal"] or Decimal("0.00")

    # Multi-branch comparison for the selected period
    branch_comparison = []
    for b in branches:
        b_sales = Sale.objects.filter(
            branch=b,
            status__in=[Sale.STATUS_COMPLETED, Sale.STATUS_PARTIAL_REFUND],
            created_at__date__gte=start_date,
        ).aggregate(t=Sum("total"))["t"] or Decimal("0.00")
        b_count = Sale.objects.filter(
            branch=b,
            status__in=[Sale.STATUS_COMPLETED, Sale.STATUS_PARTIAL_REFUND],
            created_at__date__gte=start_date,
        ).count()
        branch_comparison.append({
            "branch": b,
            "sales": b_sales,
            "count": b_count,
        })

    context = {
        "branches": branches,
        "selected_branch": branch,
        "branch_comparison": branch_comparison,
        "today_sales": today_sales,
        "today_count": today_count,
        "period_sales": period_sales,
        "period_count": period_count,
        "gross_profit": line_profit,
        "inventory_value": inventory_value,
        "low_stock": low_stock,
        "out_of_stock": out_of_stock,
        "recent_sales": recent_sales,
        "customer_balance": customer_balance,
        "supplier_balance": supplier_balance,
        "days": days,
        "today": today,
    }
    return render(request, "dashboard/home.html", context)


@login_required
def today_home(request):
    today = timezone.localdate()
    branch = getattr(request.user, "default_branch", None)
    branch_id = branch.pk if branch else None

    sales_today = Sale.objects.filter(
        status__in=[Sale.STATUS_COMPLETED, Sale.STATUS_PARTIAL_REFUND],
        created_at__date=today,
    )
    if branch_id:
        sales_today = sales_today.filter(branch_id=branch_id)

    total_sales = sales_today.aggregate(t=Sum("total"))["t"] or Decimal("0.00")
    sales_count = sales_today.count()

    payments_today = SalePayment.objects.filter(timestamp__date=today)
    if branch_id:
        payments_today = payments_today.filter(sale__branch_id=branch_id)

    cash_payments = payments_today.filter(method=SalePayment.METHOD_CASH)
    cash_gross = cash_payments.aggregate(t=Sum("amount"))["t"] or Decimal("0.00")

    change_given = Decimal("0.00")
    for sale in sales_today.select_related():
        change_given += sale.change_due or Decimal("0.00")

    cash_net = max(Decimal("0.00"), cash_gross - change_given)
    ecocash_total = payments_today.filter(
        method=SalePayment.METHOD_ECOCASH
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")
    card_total = payments_today.filter(
        method=SalePayment.METHOD_CARD
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")
    bank_total = payments_today.filter(
        method=SalePayment.METHOD_BANK
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")
    credit_total = payments_today.filter(
        method=SalePayment.METHOD_CREDIT
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")

    low_stock = Product.objects.filter(
        status=Product.STATUS_ACTIVE,
        stock_on_hand__gt=0,
        stock_on_hand__lte=F("reorder_level"),
    ).select_related("unit")[:5]
    out_of_stock = Product.objects.filter(
        status=Product.STATUS_ACTIVE,
        stock_on_hand__lte=0,
    ).select_related("unit")[:5]

    return render(request, "dashboard/today.html", {
        "today": today,
        "total_sales": total_sales,
        "sales_count": sales_count,
        "cash_total": cash_net,
        "cash_gross": cash_gross,
        "change_given": change_given,
        "ecocash_total": ecocash_total,
        "card_total": card_total + bank_total,
        "credit_total": credit_total,
        "low_stock": low_stock,
        "out_of_stock": out_of_stock,
    })