from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.customers.models import Customer
from apps.inventory.models import Product, StockMovement
from apps.purchasing.models import SupplierInvoice
from apps.sales.models import Sale, SalePayment


@login_required
def dashboard_home(request):
    branch = getattr(request.user, "default_branch", None)
    branch_id = request.GET.get("branch") or (branch.pk if branch else None)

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

    # Gross profit from sale lines
    line_profit = Decimal("0.00")
    for s in period_sales_qs.prefetch_related("lines"):
        for l in s.lines.all():
            line_profit += (l.line_total - (l.unit_cost * l.quantity))

    # Inventory value
    inv_qs = Product.objects.all()
    inventory_value = Decimal("0.00")
    for p in inv_qs:
        inventory_value += p.stock_on_hand * p.purchase_price

    low_stock = Product.objects.filter(
        stock_on_hand__gt=0, stock_on_hand__lte=F("reorder_level")
    )[:10]
    out_of_stock = Product.objects.filter(stock_on_hand__lte=0)[:10]

    # Recent sales
    recent_sales = sales_qs.select_related("cashier", "customer")[:8]

    # Customer outstanding (sum of unpaid credit sales)
    customer_balance = Decimal("0.00")
    credit_sales = Sale.objects.filter(sale_type=Sale.TYPE_CREDIT)
    if branch_id:
        credit_sales = credit_sales.filter(branch_id=branch_id)
    for cs in credit_sales:
        customer_balance += max(Decimal("0.00"), cs.total - cs.paid_total)

    supplier_balance = SupplierInvoice.objects.aggregate(
        bal=Sum(F("total") - F("paid_amount"))
    )["bal"] or Decimal("0.00")

    # Top products in period
    top_products = (
        Product.objects.filter(sale_lines__sale__in=period_sales_qs)
        .annotate(sold_qty=Sum("sale_lines__quantity"))
        .order_by("-sold_qty")[:5]
    )

    context = {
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
        "top_products": top_products,
        "days": days,
        "today": today,
    }
    return render(request, "dashboard/home.html", context)