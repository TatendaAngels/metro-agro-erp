from django.core.management.base import BaseCommand
from apps.fiscalisation.models import FiscalReceipt


class Command(BaseCommand):
    help = "Report pending and failed fiscal receipts."

    def handle(self, *args, **options):
        pending = FiscalReceipt.objects.filter(status=FiscalReceipt.STATUS_PENDING).count()
        failed = FiscalReceipt.objects.filter(status=FiscalReceipt.STATUS_FAILED).count()
        fiscalised = FiscalReceipt.objects.filter(status=FiscalReceipt.STATUS_FISCALISED).count()
        self.stdout.write(f"Fiscal receipts: pending={pending} failed={failed} fiscalised={fiscalised}")
        for r in FiscalReceipt.objects.filter(status=FiscalReceipt.STATUS_FAILED)[:20]:
            self.stdout.write(
                self.style.WARNING(f"  FAIL {r.sale.sale_number}: {r.error_message}")
            )