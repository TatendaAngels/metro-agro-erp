from django.core.management.base import BaseCommand

from apps.core.models import Category, UnitOfMeasure

COMMON_UNITS = [
    ("Piece", "pc"),
    ("Kilogram", "kg"),
    ("Gram", "g"),
    ("Litre", "L"),
    ("Millilitre", "ml"),
    ("Bag", "bag"),
    ("Box", "box"),
    ("Bottle", "btl"),
    ("Pack", "pk"),
    ("Bucket", "bkt"),
    ("Roll", "roll"),
    ("Metre", "m"),
]

COMMON_CATEGORIES = [
    "Seeds",
    "Fertilisers",
    "Stock Feeds",
    "Veterinary & Chemicals",
    "Crop Protection",
    "Sprayers & Accessories",
    "Irrigation",
    "Poultry Equipment",
    "Livestock Supplies",
    "General Hardware",
    "Household Essentials",
]


class Command(BaseCommand):
    help = "Preload common units of measure and categories (safe to run multiple times)."

    def handle(self, *args, **options):
        created_units = 0
        for name, code in COMMON_UNITS:
            _, created = UnitOfMeasure.objects.get_or_create(
                code=code, defaults={"name": name, "is_active": True}
            )
            if created:
                created_units += 1

        created_cats = 0
        for name in COMMON_CATEGORIES:
            _, created = Category.objects.get_or_create(
                name=name, parent=None, defaults={"is_active": True}
            )
            if created:
                created_cats += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Shop defaults ready: {created_units} new units, {created_cats} new categories."
            )
        )
