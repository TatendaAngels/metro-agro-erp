"""
Inventory service layer.
ALL stock mutations MUST go through this module so that:
1. StockMovement ledger and StockBatch quantities stay in sync.
2. Product.stock_on_hand cache is updated inside the same DB transaction.
3. Invalid stock operations (e.g. removing more than available) are blocked.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Product, StockAdjustment, StockBatch, StockMovement


class InsufficientStockError(Exception):
    pass


def _update_product_cache(product: Product, delta: Decimal) -> None:
    product.stock_on_hand = (product.stock_on_hand or Decimal("0")) + delta
    product.save(update_fields=["stock_on_hand", "updated_at"])


@transaction.atomic
def receive_stock(
    *,
    product: Product,
    branch,
    warehouse,
    quantity: Decimal,
    unit_cost: Decimal = Decimal("0"),
    movement_type: str = StockMovement.TYPE_RECEIPT,
    batch_number: str = "",
    lot_number: str = "",
    expiry_date=None,
    reason: str = "",
    reference_type: str = "",
    reference_id: str = "",
    user=None,
) -> StockMovement:
    """
    Receive positive stock into a branch/warehouse.
    Creates a StockBatch if product.track_batch is True; otherwise uses
    a default 'UNBATCHED' batch for ledger consistency.
    """
    if quantity <= 0:
        raise ValueError("Quantity to receive must be positive.")

    batch = None
    if product.track_batch:
        if not batch_number:
            raise ValueError(
                f"Product {product.sku} requires a batch number for receiving."
            )
        if product.track_expiry and not expiry_date:
            raise ValueError(
                f"Product {product.sku} requires an expiry date for receiving."
            )
        batch, created = StockBatch.objects.get_or_create(
            product=product,
            branch=branch,
            warehouse=warehouse,
            batch_number=batch_number,
            defaults={
                "lot_number": lot_number,
                "expiry_date": expiry_date,
                "unit_cost": unit_cost,
                "quantity_received": Decimal("0"),
                "quantity_remaining": Decimal("0"),
            },
        )
        if not created:
            # update existing batch metadata only if fields were provided
            if lot_number and not batch.lot_number:
                batch.lot_number = lot_number
            if expiry_date and not batch.expiry_date:
                batch.expiry_date = expiry_date
        batch.quantity_received += quantity
        batch.quantity_remaining += quantity
        batch.save()
    else:
        # unbatch products still need a batch row for the ledger FK
        batch, _ = StockBatch.objects.get_or_create(
            product=product,
            branch=branch,
            warehouse=warehouse,
            batch_number="UNBATCHED",
            defaults={
                "expiry_date": None,
                "unit_cost": unit_cost,
                "quantity_received": Decimal("0"),
                "quantity_remaining": Decimal("0"),
            },
        )
        batch.quantity_received += quantity
        batch.quantity_remaining += quantity
        batch.save()

    movement = StockMovement.objects.create(
        product=product,
        branch=branch,
        warehouse=warehouse,
        batch=batch,
        movement_type=movement_type,
        quantity=quantity,
        unit_cost=unit_cost,
        reference_type=reference_type,
        reference_id=reference_id,
        reason=reason,
        created_by=user,
    )
    _update_product_cache(product, quantity)
    return movement


@transaction.atomic
def issue_stock(
    *,
    product: Product,
    branch,
    warehouse,
    quantity: Decimal,
    movement_type: str = StockMovement.TYPE_SALE,
    reference_type: str = "",
    reference_id: str = "",
    reason: str = "",
    user=None,
    allow_negative: bool = False,
):
    """
    Remove stock using FEFO (First-Expired-First-Out).
    Returns a list of (StockMovement, quantity_taken) tuples.
    Raises InsufficientStockError unless allow_negative=True.
    """
    if quantity <= 0:
        raise ValueError("Quantity to issue must be positive.")

    batches = list(
        StockBatch.objects.select_for_update()
        .filter(
            product=product,
            branch=branch,
            warehouse=warehouse,
            quantity_remaining__gt=0,
        )
        .order_by("expiry_date", "received_at", "id")
    )

    available = sum((b.quantity_remaining for b in batches), Decimal("0"))
    if available < quantity and not allow_negative:
        raise InsufficientStockError(
            f"Insufficient stock for {product.sku}. Available {available}, requested {quantity}."
        )

    remaining = quantity
    results = []
    for batch in batches:
        if remaining <= 0:
            break
        take = min(batch.quantity_remaining, remaining)
        batch.quantity_remaining -= take
        batch.save(update_fields=["quantity_remaining"])
        mv = StockMovement.objects.create(
            product=product,
            branch=branch,
            warehouse=warehouse,
            batch=batch,
            movement_type=movement_type,
            quantity=-take,
            unit_cost=batch.unit_cost,
            reference_type=reference_type,
            reference_id=reference_id,
            reason=reason,
            created_by=user,
        )
        results.append((mv, take))
        remaining -= take

    if remaining > 0:
        # allow_negative path (e.g. offline oversell reconciliation)
        mv = StockMovement.objects.create(
            product=product,
            branch=branch,
            warehouse=warehouse,
            batch=None,
            movement_type=movement_type,
            quantity=-remaining,
            unit_cost=product.purchase_price,
            reference_type=reference_type,
            reference_id=reference_id,
            reason=(reason + " [oversell]").strip(),
            created_by=user,
        )
        results.append((mv, remaining))

    _update_product_cache(product, -quantity)
    return results


@transaction.atomic
def approve_adjustment(adjustment: StockAdjustment, user=None) -> StockAdjustment:
    """
    Apply an approved StockAdjustment. Each line becomes a StockMovement
    (positive -> receive as adjustment, negative -> issue as adjustment).
    """
    if adjustment.status != StockAdjustment.STATUS_DRAFT:
        raise ValueError("Only draft adjustments can be approved.")

    for line in adjustment.lines.select_related("product"):
        if line.quantity_delta > 0:
            receive_stock(
                product=line.product,
                branch=adjustment.branch,
                warehouse=adjustment.warehouse,
                quantity=line.quantity_delta,
                unit_cost=line.unit_cost,
                movement_type=StockMovement.TYPE_ADJUSTMENT,
                batch_number="UNBATCHED" if not line.product.track_batch else "",
                reason=adjustment.reason,
                reference_type="StockAdjustment",
                reference_id=str(adjustment.pk),
                user=user,
            )
        elif line.quantity_delta < 0:
            issue_stock(
                product=line.product,
                branch=adjustment.branch,
                warehouse=adjustment.warehouse,
                quantity=-line.quantity_delta,
                movement_type=StockMovement.TYPE_ADJUSTMENT,
                reference_type="StockAdjustment",
                reference_id=str(adjustment.pk),
                reason=adjustment.reason,
                user=user,
            )

    adjustment.status = StockAdjustment.STATUS_APPROVED
    adjustment.approved_by = user
    adjustment.approved_at = timezone.now()
    adjustment.save()
    return adjustment

@transaction.atomic
def dispatch_transfer(transfer, user=None):
    """
    Move stock out of source warehouse into transit.
    """
    from .models import StockTransfer

    if transfer.status != StockTransfer.STATUS_DRAFT:
        raise ValueError("Only draft transfers can be dispatched.")
    if transfer.from_branch_id == transfer.to_branch_id and transfer.from_warehouse_id == transfer.to_warehouse_id:
        raise ValueError("Source and destination must differ.")

    for line in transfer.lines.select_related("product"):
        if line.quantity <= 0:
            raise ValueError("Transfer line quantity must be positive.")
        issue_stock(
            product=line.product,
            branch=transfer.from_branch,
            warehouse=transfer.from_warehouse,
            quantity=line.quantity,
            movement_type=StockMovement.TYPE_TRANSFER_OUT,
            reference_type="StockTransfer",
            reference_id=transfer.reference,
            reason=f"Transfer {transfer.reference} to {transfer.to_branch.code}",
            user=user,
        )

    transfer.status = StockTransfer.STATUS_IN_TRANSIT
    transfer.approved_by = user
    transfer.dispatched_at = timezone.now()
    transfer.save()
    return transfer


@transaction.atomic
def receive_transfer(transfer, user=None):
    """
    Receive stock into destination warehouse.
    """
    from .models import StockTransfer

    if transfer.status != StockTransfer.STATUS_IN_TRANSIT:
        raise ValueError("Only in-transit transfers can be received.")

    for line in transfer.lines.select_related("product"):
        receive_stock(
            product=line.product,
            branch=transfer.to_branch,
            warehouse=transfer.to_warehouse,
            quantity=line.quantity,
            unit_cost=line.unit_cost,
            movement_type=StockMovement.TYPE_TRANSFER_IN,
            batch_number=line.batch_number or "",
            expiry_date=line.expiry_date,
            reason=f"Transfer {transfer.reference} from {transfer.from_branch.code}",
            reference_type="StockTransfer",
            reference_id=transfer.reference,
            user=user,
        )

    transfer.status = StockTransfer.STATUS_RECEIVED
    transfer.received_at = timezone.now()
    transfer.save()
    return transfer


@transaction.atomic
def approve_stock_count(count, user=None):
    """
    Convert a stock count into a StockAdjustment and apply variances.
    """
    from .models import StockAdjustment, StockAdjustmentLine, StockCount

    if count.status != StockCount.STATUS_DRAFT:
        raise ValueError("Only draft stock counts can be approved.")

    adj = StockAdjustment.objects.create(
        branch=count.branch,
        warehouse=count.warehouse,
        reason=f"Stock count #{count.pk}: {count.notes}".strip(),
        created_by=user,
    )
    for line in count.lines.select_related("product"):
        if line.variance == 0:
            continue
        StockAdjustmentLine.objects.create(
            adjustment=adj,
            product=line.product,
            quantity_delta=line.variance,
            unit_cost=line.product.purchase_price,
            note=line.note,
        )
    approve_adjustment(adj, user=user)

    count.status = StockCount.STATUS_APPROVED
    count.approved_by = user
    count.approved_at = timezone.now()
    count.save()
    return count