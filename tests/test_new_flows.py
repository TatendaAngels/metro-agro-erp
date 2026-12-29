from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import User
from apps.core.models import (
    Branch,
    BusinessSettings,
    Category,
    UnitOfMeasure,
    Warehouse,
)
from apps.inventory.models import Product
from apps.inventory.services import receive_stock
from apps.sales.models import Sale
from apps.sales.services import create_sale


class NewFlowsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="owner@test.com",
            password="TestPass123!",
        )
        self.branch = Branch.objects.create(
            name="Main",
            code="MAIN",
            currency="USD",
        )
        self.user.default_branch = self.branch
        self.user.save()
        self.warehouse = Warehouse.objects.create(
            branch=self.branch,
            name="WH1",
            code="WH1",
        )
        category = Category.objects.create(name="Seeds")
        unit = UnitOfMeasure.objects.create(name="Kilogram", code="kg")
        self.product = Product.objects.create(
            name="Maize Seed",
            sku="SEED-1",
            category=category,
            unit=unit,
            purchase_price=Decimal("8.00"),
            selling_price=Decimal("12.00"),
            stock_on_hand=Decimal("0"),
        )
        BusinessSettings.get_solo()

    def test_receive_stock_adds_to_existing_stock(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("2"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("5"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("7"))

    def test_sale_updates_stock_and_creates_sale(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("10"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        sale = create_sale(
            branch=self.branch,
            warehouse=self.warehouse,
            cashier=self.user,
            items=[{
                "product": self.product,
                "quantity": Decimal("1"),
                "unit_price": Decimal("12.00"),
            }],
            payments=[{"method": "cash", "amount": Decimal("12.00")}],
        )
        self.assertEqual(Sale.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("9"))
        self.assertTrue(sale.sale_number.startswith("S"))
