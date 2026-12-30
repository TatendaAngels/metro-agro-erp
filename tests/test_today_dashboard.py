from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Branch, Category, UnitOfMeasure
from apps.inventory.models import Product
from apps.sales.models import Sale, SalePayment


class TodayDashboardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="today@test.com",
            password="TestPass123!",
        )
        self.branch = Branch.objects.create(name="Main", code="MAIN")
        self.other_branch = Branch.objects.create(name="Other", code="OTHER")
        self.user.default_branch = self.branch
        self.user.save()
        self.category = Category.objects.create(name="Seeds")
        self.unit = UnitOfMeasure.objects.create(name="Kilogram", code="kg")
        self.client.force_login(self.user)

    def make_sale(
        self,
        *,
        number,
        branch,
        status=Sale.STATUS_COMPLETED,
        total,
        change_due=Decimal("0.00"),
    ):
        return Sale.objects.create(
            sale_number=number,
            branch=branch,
            cashier=self.user,
            status=status,
            total=total,
            change_due=change_due,
            created_at=timezone.now(),
        )

    def test_today_summary_aggregates_payments_for_default_branch(self):
        sale = self.make_sale(
            number="TODAY-MAIN-1",
            branch=self.branch,
            total=Decimal("100.00"),
            change_due=Decimal("5.00"),
        )
        SalePayment.objects.create(
            sale=sale,
            method=SalePayment.METHOD_CASH,
            amount=Decimal("30.00"),
        )
        SalePayment.objects.create(
            sale=sale,
            method=SalePayment.METHOD_ECOCASH,
            amount=Decimal("20.00"),
        )
        SalePayment.objects.create(
            sale=sale,
            method=SalePayment.METHOD_CARD,
            amount=Decimal("10.00"),
        )
        SalePayment.objects.create(
            sale=sale,
            method=SalePayment.METHOD_BANK,
            amount=Decimal("4.00"),
        )
        SalePayment.objects.create(
            sale=sale,
            method=SalePayment.METHOD_CREDIT,
            amount=Decimal("40.00"),
        )

        other_sale = self.make_sale(
            number="TODAY-OTHER-1",
            branch=self.other_branch,
            total=Decimal("500.00"),
        )
        SalePayment.objects.create(
            sale=other_sale,
            method=SalePayment.METHOD_CASH,
            amount=Decimal("500.00"),
        )

        low_stock = Product.objects.create(
            name="Low Stock Seed",
            sku="LOW-01",
            category=self.category,
            unit=self.unit,
            stock_on_hand=Decimal("2"),
            reorder_level=Decimal("5"),
        )
        out_of_stock = Product.objects.create(
            name="Out Seed",
            sku="OUT-01",
            category=self.category,
            unit=self.unit,
            stock_on_hand=Decimal("0"),
        )

        response = self.client.get(reverse("dashboard:today"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_sales"], Decimal("100.00"))
        self.assertEqual(response.context["sales_count"], 1)
        self.assertEqual(response.context["cash_total"], Decimal("25.00"))
        self.assertEqual(response.context["cash_gross"], Decimal("30.00"))
        self.assertEqual(response.context["change_given"], Decimal("5.00"))
        self.assertEqual(response.context["ecocash_total"], Decimal("20.00"))
        self.assertEqual(response.context["card_total"], Decimal("14.00"))
        self.assertEqual(response.context["credit_total"], Decimal("40.00"))
        self.assertContains(response, "Today at a Glance")
        self.assertContains(response, low_stock.name)
        self.assertContains(response, out_of_stock.name)

    def test_root_redirects_to_today_and_sidebar_links_there(self):
        response = self.client.get("/")

        self.assertRedirects(response, "/dashboard/today/", fetch_redirect_response=False)
        today_response = self.client.get(reverse("dashboard:today"))
        self.assertContains(
            today_response,
            f'href="{reverse("dashboard:today")}"',
            html=False,
        )
