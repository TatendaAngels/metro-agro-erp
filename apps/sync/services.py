"""
Offline sync service.
- Idempotent per client_transaction_uuid.
- Delegates actual sale creation to apps.sales.services.create_sale.
- Records SyncBatch and SyncItem audit records.
- Flags stock conflicts safely (does not silently corrupt stock).
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.customers.models import Customer
from apps.inventory.models import Product
from apps.sales.models import Sale
from apps.sales.services import create_sale

from .models import Device, SyncBatch, SyncItem


@transaction.atomic
def sync_offline_sales(*, user, branch, warehouse, device_uuid: str, items: list[dict]) -> SyncBatch:
    device, _ = Device.objects.get_or_create(
        device_uuid=device_uuid or "unknown-device",
        defaults={"branch": branch, "user": user},
    )
    if branch and device.branch_id != branch.pk:
        device.branch = branch
        device.user = user
        device.save(update_fields=["branch", "user", "last_seen"])

    batch = SyncBatch.objects.create(
        device=device,
        user=user,
        branch=branch,
        items_total=len(items),
    )

    applied = duplicate = failed = 0

    for item in items:
        client_uuid = (item.get("client_transaction_uuid") or "").strip()
        if not client_uuid:
            SyncItem.objects.create(
                batch=batch,
                client_transaction_uuid="",
                payload=item,
                status=SyncItem.STATUS_REJECTED,
                message="Missing client_transaction_uuid.",
            )
            failed += 1
            continue

        existing = Sale.objects.filter(client_transaction_uuid=client_uuid).first()
        if existing:
            SyncItem.objects.create(
                batch=batch,
                client_transaction_uuid=client_uuid,
                payload=item,
                status=SyncItem.STATUS_DUPLICATE,
                message=f"Already synced as {existing.sale_number}.",
                sale=existing,
            )
            duplicate += 1
            continue

        try:
            resolved_items = []
            for row in item.get("items") or []:
                product = Product.objects.get(pk=row["product_id"])
                resolved_items.append({
                    "product": product,
                    "quantity": Decimal(str(row["quantity"])),
                    "unit_price": Decimal(str(row.get("unit_price", product.selling_price))),
                    "discount": Decimal(str(row.get("discount", "0"))),
                    "tax_rate": Decimal(str(row.get("tax_rate", product.tax_rate))),
                })

            resolved_payments = [
                {
                    "method": p.get("method", "cash"),
                    "amount": Decimal(str(p["amount"])),
                    "reference": p.get("reference", ""),
                }
                for p in (item.get("payments") or [])
            ]

            customer = None
            if item.get("customer_id"):
                customer = Customer.objects.filter(pk=item["customer_id"]).first()

            sale = create_sale(
                branch=branch,
                warehouse=warehouse,
                cashier=user,
                customer=customer,
                items=resolved_items,
                payments=resolved_payments,
                client_transaction_uuid=client_uuid,
                device_id=device_uuid,
                is_offline_origin=True,
                allow_negative_stock=False,
            )

            SyncItem.objects.create(
                batch=batch,
                client_transaction_uuid=client_uuid,
                payload=item,
                status=SyncItem.STATUS_APPLIED,
                message=f"Synced as {sale.sale_number}.",
                sale=sale,
            )
            applied += 1
        except Exception as exc:
            SyncItem.objects.create(
                batch=batch,
                client_transaction_uuid=client_uuid,
                payload=item,
                status=SyncItem.STATUS_CONFLICT,
                message=str(exc),
            )
            failed += 1

    batch.items_applied = applied
    batch.items_duplicate = duplicate
    batch.items_failed = failed
    if failed == 0:
        batch.status = SyncBatch.STATUS_SUCCESS
    elif applied > 0 or duplicate > 0:
        batch.status = SyncBatch.STATUS_PARTIAL
    else:
        batch.status = SyncBatch.STATUS_FAILED
    batch.completed_at = timezone.now()
    batch.save()
    return batch