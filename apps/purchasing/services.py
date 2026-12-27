"""
Purchasing service layer.
Enforces:
- Stock increases ONLY when a GRN is received and stock_applied=False.
- GRN receiving is atomic: stock, batch, PO quantities and status update together.
- Supplier payments allocate to invoices and update paid_amount/status.
- Purchase returns reverse stock via inventory services.
"""
from decimal import Decimal
import logging

from django.db import transaction
from django.utils import timezone

from apps.inventory.models import Product, StockMovement
from apps.inventory.services import issue_stock, receive_stock

from .models import (
    GoodsReceivedNote,
    PurchaseOrder,
    PurchaseReturn,
    SupplierInvoice,
    SupplierPayment,
    SupplierPaymentAllocation,
)


class ReceivingError(Exception):
    pass


logger = logging.getLogger(__name__)


@transaction.atomic
def receive_grn(grn: GoodsReceivedNote, user=None) -> GoodsReceivedNote:
    """
    Apply a GoodsReceivedNote to stock. Idempotent: calling twice does nothing.
    Also updates linked PurchaseOrder lines and status if applicable.
    """
    if grn.stock_applied:
        return grn

    for line in grn.lines.select_related("product", "purchase_order_line"):
        if line.quantity <= 0:
            raise ReceivingError("GRN line quantity must be positive.")

        receive_stock(
            product=line.product,
            branch=grn.branch,
            warehouse=grn.warehouse,
            quantity=line.quantity,
            unit_cost=line.unit_cost,
            movement_type=StockMovement.TYPE_RECEIPT,
            batch_number=line.batch_number or "",
            lot_number=line.lot_number or "",
            expiry_date=line.expiry_date,
            reason=grn.notes or f"GRN {grn.grn_number}",
            reference_type="GoodsReceivedNote",
            reference_id=str(grn.pk),
            user=user or grn.received_by,
        )

        if line.purchase_order_line:
            pol = line.purchase_order_line
            pol.quantity_received = (pol.quantity_received or Decimal("0")) + line.quantity
            pol.save(update_fields=["quantity_received"])

    if grn.purchase_order:
        po = grn.purchase_order
        all_received = all(
            (l.quantity_received or Decimal("0")) >= l.quantity
            for l in po.lines.all()
        )
        any_received = any(
            (l.quantity_received or Decimal("0")) > 0 for l in po.lines.all()
        )
        if all_received:
            po.status = PurchaseOrder.STATUS_RECEIVED
        elif any_received:
            po.status = PurchaseOrder.STATUS_PARTIAL
        po.save(update_fields=["status"])

    grn.stock_applied = True
    grn.save(update_fields=["stock_applied"])

    from apps.core.models import BusinessSettings
    from apps.accounting.services import post_grn_journal

    entry, error = post_grn_journal(
        grn,
        BusinessSettings.get_solo(),
        user=user or grn.received_by,
    )
    if error and error != "already_posted":
        logger.warning(
            "Could not post GRN %s to the accounting ledger: %s",
            grn.grn_number,
            error,
        )
    return grn


@transaction.atomic
def record_supplier_payment(
    *,
    supplier,
    amount: Decimal,
    method: str = "cash",
    reference: str = "",
    payment_date=None,
    notes: str = "",
    allocations: list[dict] | None = None,
    user=None,
) -> SupplierPayment:
    """
    Record a supplier payment and optionally allocate it to invoices.
    allocations = [{"invoice": SupplierInvoice, "amount": Decimal}, ...]
    """
    if amount <= 0:
        raise ValueError("Payment amount must be positive.")

    payment = SupplierPayment.objects.create(
        supplier=supplier,
        amount=amount,
        method=method,
        reference=reference,
        payment_date=payment_date or timezone.localdate(),
        notes=notes,
        recorded_by=user,
    )

    total_allocated = Decimal("0")
    for alloc in allocations or []:
        invoice: SupplierInvoice = alloc["invoice"]
        alloc_amount: Decimal = alloc["amount"]
        if invoice.supplier_id != supplier.pk:
            raise ValueError("Invoice does not belong to this supplier.")
        if alloc_amount <= 0:
            continue
        if alloc_amount > invoice.balance:
            raise ValueError(
                f"Allocation {alloc_amount} exceeds invoice {invoice.invoice_number} balance {invoice.balance}."
            )
        SupplierPaymentAllocation.objects.create(
            payment=payment, invoice=invoice, amount=alloc_amount,
        )
        invoice.paid_amount += alloc_amount
        if invoice.paid_amount >= invoice.total:
            invoice.status = SupplierInvoice.STATUS_PAID
        elif invoice.paid_amount > 0:
            invoice.status = SupplierInvoice.STATUS_PARTIAL
        invoice.save(update_fields=["paid_amount", "status"])
        total_allocated += alloc_amount

    if total_allocated > amount:
        raise ValueError("Allocated total exceeds payment amount.")

    from apps.core.models import BusinessSettings
    from apps.accounting.services import post_supplier_payment_journal

    entry, error = post_supplier_payment_journal(
        payment,
        BusinessSettings.get_solo(),
        user=user,
    )
    if error and error != "already_posted":
        logger.warning(
            "Could not post supplier payment %s to the accounting ledger: %s",
            payment.pk,
            error,
        )

    return payment


@transaction.atomic
def process_purchase_return(purchase_return: PurchaseReturn, user=None) -> PurchaseReturn:
    """
    Reverse stock for a purchase return.
    Raises InsufficientStockError if stock is not available to return.
    """
    total = Decimal("0")
    for line in purchase_return.lines.select_related("product"):
        if line.quantity <= 0:
            raise ValueError("Return quantity must be positive.")
        issue_stock(
            product=line.product,
            branch=purchase_return.branch,
            warehouse=purchase_return.warehouse,
            quantity=line.quantity,
            movement_type=StockMovement.TYPE_RETURN_OUT,
            reference_type="PurchaseReturn",
            reference_id=str(purchase_return.pk),
            reason=purchase_return.reason,
            user=user or purchase_return.processed_by,
            allow_negative=False,
        )
        total += line.quantity * line.unit_cost

    purchase_return.total = total
    purchase_return.save(update_fields=["total"])
    return purchase_return