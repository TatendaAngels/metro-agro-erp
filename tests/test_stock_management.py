from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.core.models import Branch, Category, UnitOfMeasure, Warehouse
from apps.inventory.models import Product, StockMovement
from apps.inventory.services import receive_stock


class StockManagementTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            email="stock@test.com",
            password="TestPass123!",
        )
        self.branch = Branch.objects.create(name="Main", code="MAIN")
        self.user.default_branch = self.branch
        self.user.save()
        self.warehouse = Warehouse.objects.create(
            branch=self.branch,
            name="Main WH",
            code="MAINWH",
        )
        self.category = Category.objects.create(name="Seeds")
        self.unit = UnitOfMeasure.objects.create(name="Kilogram", code="kg")
        self.product = Product.objects.create(
            name="Maize Seed",
            sku="SEED-01",
            category=self.category,
            unit=self.unit,
            purchase_price=Decimal("8.00"),
            selling_price=Decimal("12.00"),
            stock_on_hand=Decimal("0"),
            status=Product.STATUS_ACTIVE,
        )
        self.client.force_login(self.user)

    def test_removing_stock_records_damage_movement(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("5"),
            user=self.user,
        )

        response = self.client.post(reverse("webui:remove_stock"), {
            "product": self.product.pk,
            "warehouse": self.warehouse.pk,
            "quantity": "2",
            "reason_type": "damage",
            "note": "Bag torn",
        })

        self.assertRedirects(response, reverse("webui:stock_hub"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("3"))
        movement = StockMovement.objects.get(
            reference_type="ManualRemoveStock",
            movement_type=StockMovement.TYPE_DAMAGE,
        )
        self.assertEqual(movement.quantity, Decimal("-2"))
        self.assertEqual(movement.reason, "Damaged: Bag torn")

    def test_removing_more_than_available_keeps_stock_unchanged(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("1"),
            user=self.user,
        )

        response = self.client.post(reverse("webui:remove_stock"), {
            "product": self.product.pk,
            "warehouse": self.warehouse.pk,
            "quantity": "2",
            "reason_type": "expiry",
            "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("1"))
        self.assertFalse(StockMovement.objects.filter(
            reference_type="ManualRemoveStock"
        ).exists())

    def test_removal_cannot_target_another_branch_warehouse(self):
        other_branch = Branch.objects.create(name="Other", code="OTHER")
        other_warehouse = Warehouse.objects.create(
            branch=other_branch,
            name="Other WH",
            code="OTHERWH",
        )

        response = self.client.post(reverse("webui:remove_stock"), {
            "product": self.product.pk,
            "warehouse": other_warehouse.pk,
            "quantity": "1",
            "reason_type": "correction",
            "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"]["warehouse"].errors)
        self.assertFalse(StockMovement.objects.filter(
            reference_type="ManualRemoveStock"
        ).exists())

    def test_stock_hub_renders_recent_history_and_actions(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("3"),
            user=self.user,
        )

        response = self.client.get(reverse("webui:stock_hub"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock Management")
        self.assertContains(response, "Remove / Damage Stock")
        self.assertContains(response, "Maize Seed")
