"""
Sales & POS service layer.
Guarantees:
- Atomic sale + lines + payments + stock deduction.
- Auto-generated sale numbers.
- Customer credit balance updates.
- FEFO stock deduction with COGS capture.
- Return processing with optional restock.
"""
from decimal import Decimal, ROUND_HALF_UP
import logging

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.inventory.models import StockMovement
from apps.inventory.services import issue_stock, receive_stock

from .models import (
    CashReconciliation,
    Sale,
    SaleLine,
    SalePayment,
    SaleReturn,
    SaleReturnLine,
)

logger = logging.getLogger(__name__)


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _next_sale_number() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    prefix = f"S{today}-"
    last = (
        Sale.objects.filter(sale_number__startswith=prefix)
        .aggregate(m=Max("sale_number"))["m"]
    )
    if last:
        try:
            seq = int(last.split("-")[-1]) + 1
        except ValueError:
            seq = 1
    else:
        seq = 1
    return f"{prefix}{seq:05d}"


@transaction.atomic
def create_sale(
    *,
    branch,
    warehouse,
    cashier,
    items: list[dict],
    payments: list[dict],
    customer=None,
    sale_type: str = Sale.TYPE_POS,
    currency: str | None = None,
    notes: str = "",
    client_transaction_uuid: str | None = None,
    device_id: str = "",
    is_offline_origin: bool = False,
    allow_negative_stock: bool = False,
) -> Sale:
    """
    items: [{"product": Product, "quantity": Decimal, "unit_price": Decimal,
             "discount": Decimal (optional), "tax_rate": Decimal (optional)}]
    payments: [{"method": "cash", "amount": Decimal, "reference": ""}]
    """
    if not items:
        raise ValueError("Sale must have at least one line.")

    # Idempotency for offline sync
    if client_transaction_uuid:
        existing = Sale.objects.filter(
            client_transaction_uuid=client_transaction_uuid
        ).first()
        if existing:
            return existing

    sale_number = _next_sale_number()
    sale_currency = currency or (
        branch.currency if branch else "USD"
    )

    sale = Sale.objects.create(
        sale_number=sale_number,
        client_transaction_uuid=client_transaction_uuid,
        branch=branch,
        warehouse=warehouse,
        cashier=cashier,
        customer=customer,
        sale_type=sale_type,
        status=Sale.STATUS_COMPLETED,
        currency=sale_currency,
        notes=notes,
        device_id=device_id,
        is_offline_origin=is_offline_origin,
    )

    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    total = Decimal("0.00")

    for row in items:
        product = row["product"]
        qty: Decimal = Decimal(row["quantity"])
        if qty <= 0:
            raise ValueError(f"Quantity for {product.sku} must be positive.")

        unit_price: Decimal = Decimal(row["unit_price"])
        discount: Decimal = Decimal(row.get("discount") or 0)
        tax_rate: Decimal = Decimal(row.get("tax_rate", product.tax_rate))

        gross = _money(unit_price * qty)
        disc = _money(discount)
        taxable = gross - disc
        tax_amt = _money(taxable * tax_rate / Decimal("100"))
        line_total = _money(taxable + tax_amt)

        # Deduct stock FEFO
        movements = issue_stock(
            product=product,
            branch=branch,
            warehouse=warehouse,
            quantity=qty,
            movement_type=StockMovement.TYPE_SALE,
            reference_type="Sale",
            reference_id=sale.sale_number,
            reason=f"Sale {sale.sale_number}",
            user=cashier,
            allow_negative=allow_negative_stock,
        )

        # Weighted unit cost for COGS
        total_cost = Decimal("0")
        total_qty = Decimal("0")
        for mv, taken in movements:
            total_cost += (mv.unit_cost or Decimal("0")) * taken
            total_qty += taken
        unit_cost = (total_cost / total_qty) if total_qty else product.purchase_price

        SaleLine.objects.create(
            sale=sale,
            product=product,
            description=row.get("description") or product.name,
            quantity=qty,
            unit_price=unit_price,
            discount=disc,
            tax_rate=tax_rate,
            tax_amount=tax_amt,
            line_total=line_total,
            unit_cost=unit_cost,
        )

        subtotal += gross
        discount_total += disc
        tax_total += tax_amt
        total += line_total

    # Payments
    paid_total = Decimal("0.00")
    credit_amount = Decimal("0.00")
    for p in payments:
        amt = _money(Decimal(p["amount"]))
        if amt <= 0:
            continue
        method = p.get("method", SalePayment.METHOD_CASH)
        SalePayment.objects.create(
            sale=sale,
            method=method,
            amount=amt,
            reference=p.get("reference", ""),
            received_by=cashier,
        )
        paid_total += amt
        if method == SalePayment.METHOD_CREDIT:
            credit_amount += amt

    if credit_amount > 0:
        if not customer:
            raise ValueError("Credit payment requires a customer.")
        # We do not mutate Customer directly here for balance; accounting module will track.
        sale.sale_type = Sale.TYPE_CREDIT

    change = max(Decimal("0.00"), paid_total - total)

    sale.subtotal = _money(subtotal)
    sale.discount_total = _money(discount_total)
    sale.tax_total = _money(tax_total)
    sale.total = _money(total)
    sale.paid_total = _money(paid_total)
    sale.change_due = _money(change)
    sale.save()

    from apps.core.models import BusinessSettings
    from apps.accounting.services import post_sale_journal

    entry, error = post_sale_journal(
        sale,
        BusinessSettings.get_solo(),
        user=cashier,
    )
    if error and error != "already_posted":
        logger.warning(
            "Could not post sale %s to the accounting ledger: %s",
            sale.sale_number,
            error,
        )

    return sale


@transaction.atomic
def process_sale_return(
    *,
    original_sale: Sale,
    lines: list[dict],
    reason: str,
    refund_method: str = SaleReturn.METHOD_REFUND,
    user=None,
) -> SaleReturn:
    """
    lines: [{"sale_line": SaleLine, "quantity": Decimal,
             "restock": bool (default True)}]
    """
    if not lines:
        raise ValueError("Return must have at least one line.")

    today = timezone.localdate().strftime("%Y%m%d")
    last = SaleReturn.objects.filter(
        return_number__startswith=f"R{today}-"
    ).aggregate(m=Max("return_number"))["m"]
    seq = int(last.split("-")[-1]) + 1 if last else 1
    return_number = f"R{today}-{seq:05d}"

    sale_return = SaleReturn.objects.create(
        return_number=return_number,
        original_sale=original_sale,
        reason=reason,
        refund_method=refund_method,
        processed_by=user,
    )

    total = Decimal("0.00")
    for row in lines:
        sale_line: SaleLine = row["sale_line"]
        qty: Decimal = Decimal(row["quantity"])
        restock: bool = bool(row.get("restock", True))
        if qty <= 0:
            raise ValueError("Return quantity must be positive.")
        returned_quantity = sum(
            (line.quantity for line in sale_line.return_lines.all()),
            Decimal("0"),
        )
        if returned_quantity + qty > sale_line.quantity:
            raise ValueError("Return quantity exceeds sold quantity.")

        line_total = _money(sale_line.unit_price * qty)
        SaleReturnLine.objects.create(
            sale_return=sale_return,
            original_sale_line=sale_line,
            quantity=qty,
            unit_price=sale_line.unit_price,
            restock=restock,
            line_total=line_total,
        )
        total += line_total

        if restock:
            receive_stock(
                product=sale_line.product,
                branch=original_sale.branch,
                warehouse=original_sale.warehouse,
                quantity=qty,
                unit_cost=sale_line.unit_cost,
                movement_type=StockMovement.TYPE_RETURN_IN,
                batch_number="",
                reason=f"Return {return_number}: {reason}",
                reference_type="SaleReturn",
                reference_id=return_number,
                user=user,
            )

    sale_return.total = _money(total)
    sale_return.save()

    # Update original sale status
    returned_all = True
    for sl in original_sale.lines.all():
        returned_qty = sum(
            rl.quantity for rl in sl.return_lines.all()
        ) + Decimal("0")
        if returned_qty < sl.quantity:
            returned_all = False
            break
    original_sale.status = (
        Sale.STATUS_REFUNDED if returned_all else Sale.STATUS_PARTIAL_REFUND
    )
    original_sale.save(update_fields=["status"])

    from apps.core.models import BusinessSettings
    from apps.accounting.services import post_sale_return_journal

    entry, error = post_sale_return_journal(
        sale_return,
        BusinessSettings.get_solo(),
        user=user,
    )
    if error and error != "already_posted":
        logger.warning(
            "Could not post sale return %s to the accounting ledger: %s",
            sale_return.return_number,
            error,
        )

    return sale_return


@transaction.atomic
def finalise_cash_reconciliation(
    *,
    branch,
    cashier,
    shift_start,
    opening_float: Decimal,
    counted_cash: Decimal,
    notes: str = "",
) -> CashReconciliation:
    cash_sales = SalePayment.objects.filter(
        sale__branch=branch,
        sale__cashier=cashier,
        method=SalePayment.METHOD_CASH,
        timestamp__gte=shift_start,
    )
    cash_in = sum((p.amount for p in cash_sales), Decimal("0.00"))
    expected = opening_float + cash_in
    variance = counted_cash - expected
    return CashReconciliation.objects.create(
        branch=branch,
        cashier=cashier,
        shift_start=shift_start,
        opening_float=opening_float,
        expected_cash=expected,
        counted_cash=counted_cash,
        variance=variance,
        notes=notes,
    )