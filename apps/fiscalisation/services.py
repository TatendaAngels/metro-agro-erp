"""
Fiscalisation service layer.
All sale fiscalisation flows through here so status is explicit and auditable.
"""
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.sales.models import Sale

from .models import FiscalDevice, FiscalReceipt


def _get_adapter():
    adapter_path = getattr(
        settings, "FISCALISATION_ADAPTER", "apps.fiscalisation.adapters.NullFiscalAdapter"
    )
    return import_string(adapter_path)()


@transaction.atomic
def submit_sale_for_fiscalisation(sale: Sale, device: FiscalDevice | None = None) -> FiscalReceipt:
    """
    Create or update a FiscalReceipt for the sale and attempt submission.
    Idempotent: if already fiscalised, returns existing receipt untouched.
    """
    receipt, _ = FiscalReceipt.objects.get_or_create(sale=sale, defaults={"device": device})

    if receipt.status == FiscalReceipt.STATUS_FISCALISED:
        return receipt

    if not device and sale.branch:
        device = FiscalDevice.objects.filter(branch=sale.branch, is_active=True).first()
        receipt.device = device

    adapter = _get_adapter()
    try:
        result = adapter.submit_invoice(sale=sale, device=device)
    except NotImplementedError as exc:
        result = type(
            "R", (), {"success": False, "fiscal_invoice_number": "",
                      "fiscal_signature": "", "qr_data": "", "error": str(exc)}
        )()
    except Exception as exc:
        result = type(
            "R", (), {"success": False, "fiscal_invoice_number": "",
                      "fiscal_signature": "", "qr_data": "", "error": str(exc)}
        )()

    receipt.retry_count += 1
    receipt.submitted_at = timezone.now()

    if result.success:
        receipt.status = FiscalReceipt.STATUS_FISCALISED
        receipt.fiscal_invoice_number = result.fiscal_invoice_number or ""
        receipt.fiscal_signature = result.fiscal_signature or ""
        receipt.qr_data = result.qr_data or ""
        receipt.fiscalised_at = timezone.now()
        receipt.error_message = ""
        sale.fiscal_status = "fiscalised"
    else:
        receipt.status = FiscalReceipt.STATUS_FAILED
        receipt.error_message = result.error or "Unknown fiscalisation error."
        sale.fiscal_status = "failed"

    receipt.save()
    sale.save(update_fields=["fiscal_status"])
    return receipt