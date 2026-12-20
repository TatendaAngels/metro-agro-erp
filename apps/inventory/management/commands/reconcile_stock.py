from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Sum

from apps.inventory.models import Product, StockMovement


class Command(BaseCommand):
    help = "Verify Product.stock_on_hand matches StockMovement ledger."

    def handle(self, *args, **options):
        mismatches = 0
        for product in Product.objects.all():
            ledger = (
                StockMovement.objects.filter(product=product)
                .aggregate(total=Sum("quantity"))["total"]
                or Decimal("0")
            )
            if ledger != product.stock_on_hand:
                mismatches += 1
                self.stdout.write(
                    self.style.WARNING(
                        f"Mismatch {product.sku}: ledger={ledger} "
                        f"cache={product.stock_on_hand}"
                    )
                )
        if mismatches == 0:
            self.stdout.write(self.style.SUCCESS("All stock caches match the ledger."))
        else:
            self.stdout.write(self.style.ERROR(f"{mismatches} mismatches found."))