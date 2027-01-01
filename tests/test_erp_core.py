from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounting.models import Account, JournalEntry
from apps.accounting.services import UnbalancedEntryError, post_journal_entry
from apps.core.models import Branch, BusinessSettings, Category, UnitOfMeasure, Warehouse
from apps.customers.models import Customer, CustomerPayment
from apps.inventory.models import Product, StockMovement
from apps.inventory.services import InsufficientStockError, issue_stock, receive_stock
from apps.sales.services import create_sale, process_sale_return
from apps.sync.models import SyncItem
from apps.sync.services import sync_offline_sales

User = get_user_model()


class ERPBaseTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="cashier@test.com", password="TestPass123!"
        )
        self.branch = Branch.objects.create(name="Main", code="MAIN", currency="USD")
        self.user.default_branch = self.branch
        self.user.save()
        self.warehouse = Warehouse.objects.create(
            branch=self.branch, name="Main WH", code="MAINWH"
        )
        self.category = Category.objects.create(name="Seeds")
        self.uom = UnitOfMeasure.objects.create(name="Kilogram", code="kg")
        self.product = Product.objects.create(
            name="Maize Seed 10kg",
            sku="SEED-MAIZE-10",
            category=self.category,
            unit=self.uom,
            purchase_price=Decimal("8.00"),
            selling_price=Decimal("12.00"),
            tax_rate=Decimal("15.00"),
            stock_on_hand=Decimal("0"),
        )
        self.biz = BusinessSettings.get_solo()
        self.biz.business_name = "METRO AGRO HARDWARE"
        self.biz.default_currency = "USD"
        self.biz.save()


class InventoryTests(ERPBaseTestCase):
    def test_receive_and_issue_stock_updates_cache_and_ledger(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("10"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("10"))

        issue_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("3"),
            user=self.user,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("7"))
        self.assertEqual(StockMovement.objects.filter(product=self.product).count(), 2)

    def test_issue_more_than_available_blocks(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("2"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        with self.assertRaises(InsufficientStockError):
            issue_stock(
                product=self.product,
                branch=self.branch,
                warehouse=self.warehouse,
                quantity=Decimal("5"),
                user=self.user,
            )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("2"))


class SalesTests(ERPBaseTestCase):
    def test_sale_deducts_stock_and_calculates_tax_and_change(self):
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
                "quantity": Decimal("2"),
                "unit_price": Decimal("12.00"),
                "tax_rate": Decimal("15.00"),
            }],
            payments=[{"method": "cash", "amount": Decimal("30.00")}],
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("8"))
        # 2 * 12 = 24 + 15% VAT = 27.60; paid 30 => change 2.40
        self.assertEqual(sale.total, Decimal("27.60"))
        self.assertEqual(sale.change_due, Decimal("2.40"))

    def test_sale_client_uuid_idempotent(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("5"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        payload = dict(
            branch=self.branch,
            warehouse=self.warehouse,
            cashier=self.user,
            items=[{
                "product": self.product,
                "quantity": Decimal("1"),
                "unit_price": Decimal("12.00"),
            }],
            payments=[{"method": "cash", "amount": Decimal("12.00")}],
            client_transaction_uuid="uuid-test-123",
        )
        s1 = create_sale(**payload)
        s2 = create_sale(**payload)
        self.assertEqual(s1.pk, s2.pk)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("4"))

    def test_offline_sync_duplicate_does_not_create_sale_or_deduct_stock_twice(self):
        receive_stock(
            product=self.product,
            branch=self.branch,
            warehouse=self.warehouse,
            quantity=Decimal("5"),
            unit_cost=Decimal("8.00"),
            user=self.user,
        )
        item = {
            "client_transaction_uuid": "offline-sync-uuid-1",
            "items": [{
                "product_id": self.product.pk,
                "quantity": "1",
                "unit_price": "12.00",
                "tax_rate": "0",
            }],
            "payments": [{"method": "cash", "amount": "12.00"}],
        }

        first_batch = sync_offline_sales(
            user=self.user,
            branch=self.branch,
            warehouse=self.warehouse,
            device_uuid="cashier-device-1",
            items=[item],
        )
        duplicate_batch = sync_offline_sales(
            user=self.user,
            branch=self.branch,
            warehouse=self.warehouse,
            device_uuid="cashier-device-1",
            items=[item],
        )

        self.assertEqual(first_batch.items_applied, 1)
        self.assertEqual(duplicate_batch.items_duplicate, 1)
        self.assertEqual(
            SyncItem.objects.filter(
                batch=duplicate_batch, status=SyncItem.STATUS_DUPLICATE
            ).count(),
            1,
        )
        self.assertEqual(
            self.product.movements.filter(movement_type=StockMovement.TYPE_SALE).count(),
            1,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("4"))

    def test_return_restock_increases_inventory(self):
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
                "quantity": Decimal("2"),
                "unit_price": Decimal("12.00"),
                "tax_rate": Decimal("0"),
            }],
            payments=[{"method": "cash", "amount": Decimal("24.00")}],
        )

        process_sale_return(
            original_sale=sale,
            lines=[{"sale_line": sale.lines.get(), "quantity": Decimal("1")}],
            reason="Customer returned one item",
            user=self.user,
        )

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_on_hand, Decimal("9"))
        self.assertEqual(
            StockMovement.objects.filter(
                product=self.product,
                movement_type=StockMovement.TYPE_RETURN_IN,
                quantity=Decimal("1"),
            ).count(),
            1,
        )


class AccountingTests(ERPBaseTestCase):
    def test_posted_journal_entry_balances_and_unbalanced_entry_is_rejected(self):
        cash_account = Account.objects.create(
            code="1000", name="Cash", account_type=Account.TYPE_ASSET
        )
        sales_account = Account.objects.create(
            code="4000", name="Sales", account_type=Account.TYPE_INCOME
        )

        entry = post_journal_entry(
            date=timezone.localdate(),
            description="Test balanced entry",
            branch=self.branch,
            user=self.user,
            lines=[
                {"account": cash_account, "debit": Decimal("24.00")},
                {"account": sales_account, "credit": Decimal("24.00")},
            ],
        )

        self.assertEqual(entry.status, JournalEntry.STATUS_POSTED)
        self.assertEqual(entry.total_debit, Decimal("24.00"))
        self.assertEqual(entry.total_credit, Decimal("24.00"))

        with self.assertRaises(UnbalancedEntryError):
            post_journal_entry(
                date=timezone.localdate(),
                description="Test unbalanced entry",
                branch=self.branch,
                user=self.user,
                lines=[
                    {"account": cash_account, "debit": Decimal("24.00")},
                    {"account": sales_account, "credit": Decimal("23.00")},
                ],
            )

        self.assertEqual(JournalEntry.objects.count(), 1)


class OpeningBalancesTests(ERPBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cash_account = Account.objects.create(
            code="1000", name="Cash", account_type=Account.TYPE_ASSET
        )
        self.bank_account = Account.objects.create(
            code="1100", name="Bank", account_type=Account.TYPE_ASSET
        )
        self.inventory_account = Account.objects.create(
            code="1200", name="Inventory", account_type=Account.TYPE_ASSET
        )
        self.biz.cash_account = self.cash_account
        self.biz.bank_account = self.bank_account
        self.biz.inventory_account = self.inventory_account
        self.biz.save()
        self.client.force_login(self.user)

    def test_posts_balanced_opening_entry_only_once(self):
        self.product.stock_on_hand = Decimal("3.000")
        self.product.save()
        url = reverse("webui:opening_balances")
        payload = {
            "opening_cash": "100.00",
            "opening_bank": "50.00",
            "notes": "Initial balances",
        }

        response = self.client.post(url, payload)

        self.assertRedirects(response, url)
        entry = JournalEntry.objects.get(reference_type="OpeningBalance")
        self.assertEqual(entry.total_debit, Decimal("174.00"))
        self.assertEqual(entry.total_credit, Decimal("174.00"))
        self.assertEqual(entry.lines.count(), 4)

        self.client.post(url, payload)
        self.assertEqual(
            JournalEntry.objects.filter(
                reference_type="OpeningBalance",
                status=JournalEntry.STATUS_POSTED,
            ).count(),
            1,
        )


class CustomerPaymentTests(ERPBaseTestCase):
    def setUp(self):
        super().setUp()
        self.customer = Customer.objects.create(name="Test Customer")
        self.cash_account = Account.objects.create(
            code="1000", name="Cash", account_type=Account.TYPE_ASSET
        )
        self.bank_account = Account.objects.create(
            code="1100", name="Bank", account_type=Account.TYPE_ASSET
        )
        self.ar_account = Account.objects.create(
            code="1200", name="Accounts Receivable", account_type=Account.TYPE_ASSET
        )
        self.biz.cash_account = self.cash_account
        self.biz.bank_account = self.bank_account
        self.biz.accounts_receivable = self.ar_account
        self.biz.save()
        self.client.force_login(self.user)

    def test_customer_payment_records_and_posts_to_ledger(self):
        response = self.client.post(
            reverse("webui:simple_customer_payment_add"),
            {
                "customer": self.customer.pk,
                "amount": "42.00",
                "method": "ecocash",
                "payment_date": "2027-01-01",
                "reference": "RCPT-42",
                "notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("webui:simple_customer_payments"),
        )
        payment = CustomerPayment.objects.get()
        entry = JournalEntry.objects.get(
            reference_type="CustomerPayment",
            reference_id=str(payment.pk),
        )
        self.assertEqual(entry.total_debit, Decimal("42.00"))
        self.assertEqual(entry.total_credit, Decimal("42.00"))
        self.assertEqual(
            entry.lines.get(account=self.cash_account).debit,
            Decimal("42.00"),
        )
        self.assertEqual(
            entry.lines.get(account=self.ar_account).credit,
            Decimal("42.00"),
        )
