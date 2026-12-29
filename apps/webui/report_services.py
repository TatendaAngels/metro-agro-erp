"""
Reporting service for Metro Agro Hardware ERP.
All figures come from JournalEntries, Sales, Purchases and Inventory.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.utils import timezone

from apps.accounting.models import JournalEntry, JournalLine
from apps.customers.models import Customer
from apps.inventory.models import Product, StockBatch
from apps.purchasing.models import SupplierInvoice
from apps.sales.models import Sale, SaleLine, SalePayment


def _account_totals(account_type=None, date_from=None, date_to=None):
    qs = JournalLine.objects.filter(entry__status=JournalEntry.STATUS_POSTED)
    if date_from:
        qs = qs.filter(entry__date__gte=date_from)
    if date_to:
        qs = qs.filter(entry__date__lte=date_to)
    if account_type:
        qs = qs.filter(account__account_type=account_type)
    rows = (
        qs.values("account__id", "account__code", "account__name", "account__account_type")
        .annotate(debit=Sum("debit"), credit=Sum("credit"))
        .order_by("account__code")
    )
    result = []
    for row in rows:
        debit = row["debit"] or Decimal("0.00")
        credit = row["credit"] or Decimal("0.00")
        result.append({
            "code": row["account__code"],
            "name": row["account__name"],
            "type": row["account__account_type"],
            "debit": debit,
            "credit": credit,
            "balance": debit - credit,
        })
    return result


def profit_and_loss(date_from, date_to):
    income = _account_totals("income", date_from, date_to)
    expense = _account_totals("expense", date_from, date_to)
    total_income = sum((row["credit"] - row["debit"] for row in income), Decimal("0.00"))
    total_expense = sum((row["debit"] - row["credit"] for row in expense), Decimal("0.00"))
    return {
        "income": income,
        "expense": expense,
        "total_income": total_income,
        "total_expense": total_expense,
        "net_profit": total_income - total_expense,
    }


def trial_balance(date_from, date_to):
    rows = (
        JournalLine.objects.filter(
            entry__status=JournalEntry.STATUS_POSTED,
            entry__date__gte=date_from,
            entry__date__lte=date_to,
        )
        .values("account__code", "account__name", "account__account_type")
        .annotate(debit=Sum("debit"), credit=Sum("credit"))
        .order_by("account__code")
    )
    output = []
    total_dr = total_cr = Decimal("0.00")
    for row in rows:
        debit = row["debit"] or Decimal("0.00")
        credit = row["credit"] or Decimal("0.00")
        total_dr += debit
        total_cr += credit
        output.append({
            "code": row["account__code"],
            "name": row["account__name"],
            "type": row["account__account_type"],
            "debit": debit,
            "credit": credit,
        })
    return {"rows": output, "total_debit": total_dr, "total_credit": total_cr}


def balance_sheet(as_of):
    assets = _account_totals("asset", None, as_of)
    liabilities = _account_totals("liability", None, as_of)
    equity = _account_totals("equity", None, as_of)
    income = _account_totals("income", None, as_of)
    expense = _account_totals("expense", None, as_of)

    retained_earnings = (
        sum((row["credit"] - row["debit"] for row in income), Decimal("0.00"))
        - sum((row["debit"] - row["credit"] for row in expense), Decimal("0.00"))
    )
    total_assets = sum((row["debit"] - row["credit"] for row in assets), Decimal("0.00"))
    total_liabilities = sum((row["credit"] - row["debit"] for row in liabilities), Decimal("0.00"))
    total_equity = (
        sum((row["credit"] - row["debit"] for row in equity), Decimal("0.00"))
        + retained_earnings
    )
    return {
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "total_equity": total_equity,
        "retained_earnings": retained_earnings,
        "balanced": total_assets == total_liabilities + total_equity,
    }


def cash_summary(date_from, date_to):
    cash_in = (
        SalePayment.objects.filter(
            timestamp__date__gte=date_from,
            timestamp__date__lte=date_to,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    )
    expenses = (
        JournalLine.objects.filter(
            entry__status=JournalEntry.STATUS_POSTED,
            entry__date__gte=date_from,
            entry__date__lte=date_to,
            account__account_type="expense",
        ).aggregate(total=Sum("debit"))["total"] or Decimal("0.00")
    )
    supplier_out = (
        JournalLine.objects.filter(
            entry__status=JournalEntry.STATUS_POSTED,
            entry__date__gte=date_from,
            entry__date__lte=date_to,
            account__account_type="liability",
        ).aggregate(total=Sum("debit"))["total"] or Decimal("0.00")
    )
    return {
        "cash_in": cash_in,
        "expenses": expenses,
        "supplier_payments": supplier_out,
        "net": cash_in - expenses - supplier_out,
    }


def customer_balances():
    rows = []
    for customer in Customer.objects.all().order_by("name"):
        credit_sales = Sale.objects.filter(
            customer=customer,
            sale_type=Sale.TYPE_CREDIT,
        )
        total_owed = sum(
            (max(Decimal("0"), sale.total - sale.paid_total) for sale in credit_sales),
            Decimal("0.00"),
        )
        rows.append({"customer": customer, "balance": total_owed})
    return rows


def supplier_balances():
    rows = []
    for invoice in SupplierInvoice.objects.select_related("supplier").order_by("supplier__name"):
        if invoice.balance > 0:
            rows.append({
                "supplier": invoice.supplier,
                "invoice": invoice,
                "balance": invoice.balance,
            })
    return rows


def sales_summary(date_from, date_to):
    sales = Sale.objects.filter(
        status__in=[Sale.STATUS_COMPLETED, Sale.STATUS_PARTIAL_REFUND],
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    )
    total = sales.aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    by_product = list(
        SaleLine.objects.filter(sale__in=sales)
        .values("product__name", "product__sku")
        .annotate(qty=Sum("quantity"), total=Sum("line_total"))
        .order_by("-total")
    )
    by_cashier = list(
        sales.values("cashier__email", "cashier__full_name")
        .annotate(total=Sum("total"), count=Count("id"))
    )
    return {
        "total": total,
        "count": sales.count(),
        "by_product": by_product,
        "by_cashier": by_cashier,
    }


def stock_valuation():
    rows = []
    total_value = Decimal("0.00")
    for product in Product.objects.select_related("unit", "category"):
        qty = product.stock_on_hand or Decimal("0")
        cost = product.purchase_price or Decimal("0")
        value = qty * cost
        total_value += value
        rows.append({
            "product": product,
            "qty": qty,
            "cost": cost,
            "value": value,
        })
    return {"rows": rows, "total_value": total_value}


def expiry_report(days=90):
    today = timezone.localdate()
    cutoff = today + timedelta(days=days)
    return StockBatch.objects.filter(
        expiry_date__isnull=False,
        expiry_date__lte=cutoff,
        quantity_remaining__gt=0,
    ).select_related("product", "branch", "warehouse").order_by("expiry_date")


def reorder_report():
    return Product.objects.filter(
        status=Product.STATUS_ACTIVE,
        stock_on_hand__lte=F("reorder_level"),
    ).select_related("category", "unit").order_by("stock_on_hand")
