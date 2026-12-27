from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounting.models import Account, Expense, JournalEntry
from apps.core.models import Branch, Warehouse
from apps.customers.models import Customer
from apps.purchasing.models import (
    GoodsReceivedNote,
    PurchaseOrder,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
)
from apps.webui.forms import (
    ReceiveGoodsForm,
    SimpleCustomerForm,
    SimpleExpenseForm,
    SimpleQuotationForm,
    SimplePurchaseReturnForm,
    SimpleSupplierInvoiceForm,
)


class SimpleBusinessFormsTests(TestCase):
    def test_quotation_form_accepts_optional_customer(self):
        branch = Branch.objects.create(name="Main", code="MAIN")
        form = SimpleQuotationForm(data={
            "quote_number": "",
            "branch": branch.pk,
            "customer": "",
            "valid_until": "2027-01-31",
            "notes": "",
        })

        self.assertTrue(form.is_valid(), form.errors)

    def test_customer_form_exposes_plain_language_fields(self):
        form = SimpleCustomerForm()

        self.assertEqual(
            list(form.fields),
            [
                "name", "customer_type", "phone", "email",
                "address", "credit_limit", "branch", "is_active",
            ],
        )
        self.assertEqual(form.fields["name"].label, "Customer Name")
        self.assertEqual(form.fields["branch"].queryset.count(), 0)

    def test_expense_form_only_offers_active_expense_and_asset_accounts(self):
        expense = Account.objects.create(
            code="6000",
            name="Rent",
            account_type=Account.TYPE_EXPENSE,
            is_active=True,
        )
        inactive_expense = Account.objects.create(
            code="6001",
            name="Inactive Expense",
            account_type=Account.TYPE_EXPENSE,
            is_active=False,
        )
        cash = Account.objects.create(
            code="1000",
            name="Cash",
            account_type=Account.TYPE_ASSET,
            is_active=True,
        )
        liability = Account.objects.create(
            code="2000",
            name="Payables",
            account_type=Account.TYPE_LIABILITY,
            is_active=True,
        )

        form = SimpleExpenseForm()

        self.assertEqual(list(form.fields["account"].queryset), [expense])
        self.assertEqual(list(form.fields["paid_from"].queryset), [cash])
        self.assertNotIn(inactive_expense, form.fields["account"].queryset)
        self.assertNotIn(liability, form.fields["paid_from"].queryset)

    def test_customer_form_accepts_optional_branch(self):
        form = SimpleCustomerForm(data={
            "name": "John Moyo",
            "customer_type": "retail",
            "phone": "0771234567",
            "email": "",
            "address": "",
            "credit_limit": "0",
            "branch": "",
            "is_active": "on",
        })

        self.assertTrue(form.is_valid(), form.errors)

    def test_receive_goods_form_allows_unknown_supplier(self):
        branch = Branch.objects.create(name="Main", code="MAIN")
        warehouse = Warehouse.objects.create(
            branch=branch,
            name="Main Store",
            code="MAIN",
        )
        form = ReceiveGoodsForm(data={
            "supplier": "",
            "branch": branch.pk,
            "warehouse": warehouse.pk,
            "received_date": "2026-12-27",
            "notes": "",
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["supplier"])

    def test_receive_goods_form_rejects_warehouse_from_another_branch(self):
        branch = Branch.objects.create(name="Main", code="MAIN")
        other_branch = Branch.objects.create(name="South", code="SOUTH")
        warehouse = Warehouse.objects.create(
            branch=other_branch,
            name="South Store",
            code="SOUTH",
        )
        form = ReceiveGoodsForm(data={
            "supplier": "",
            "branch": branch.pk,
            "warehouse": warehouse.pk,
            "received_date": "2026-12-27",
            "notes": "",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("warehouse", form.errors)

    def test_receive_goods_form_rejects_purchase_order_from_another_supplier(self):
        supplier = Supplier.objects.create(name="Supplier A")
        other_supplier = Supplier.objects.create(name="Supplier B")
        branch = Branch.objects.create(name="Main", code="MAIN")
        warehouse = Warehouse.objects.create(
            branch=branch,
            name="Main Store",
            code="MAIN",
        )
        purchase_order = PurchaseOrder.objects.create(
            po_number="PO-1",
            supplier=supplier,
            branch=branch,
        )
        form = ReceiveGoodsForm(data={
            "supplier": other_supplier.pk,
            "purchase_order": purchase_order.pk,
            "branch": branch.pk,
            "warehouse": warehouse.pk,
            "received_date": "2026-12-27",
            "notes": "",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("purchase_order", form.errors)

    def test_supplier_invoice_line_calculates_total(self):
        supplier = Supplier.objects.create(name="Supplier A")
        invoice = SupplierInvoice.objects.create(
            supplier=supplier,
            invoice_number="INV-1",
            invoice_date=date(2026, 12, 27),
            subtotal=Decimal("6.25"),
            tax=Decimal("0.00"),
            total=Decimal("6.25"),
        )

        line = SupplierInvoiceLine.objects.create(
            invoice=invoice,
            description="Seed",
            quantity=Decimal("2"),
            unit_cost=Decimal("3.125"),
        )

        line.refresh_from_db()
        self.assertEqual(line.line_total, Decimal("6.25"))

    def test_supplier_invoice_form_rejects_grn_from_another_supplier(self):
        supplier = Supplier.objects.create(name="Supplier A")
        other_supplier = Supplier.objects.create(name="Supplier B")
        branch = Branch.objects.create(name="Main", code="MAIN")
        warehouse = Warehouse.objects.create(
            branch=branch,
            name="Main Store",
            code="MAIN",
        )
        grn = GoodsReceivedNote.objects.create(
            grn_number="GRN-TEST-1",
            supplier=other_supplier,
            branch=branch,
            warehouse=warehouse,
        )
        form = SimpleSupplierInvoiceForm(data={
            "supplier": supplier.pk,
            "grn": grn.pk,
            "invoice_number": "INV-1",
            "invoice_date": "2026-12-27",
            "due_date": "",
            "subtotal": "100.00",
            "tax": "15.00",
            "total": "115.00",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("grn", form.errors)

    def test_purchase_return_form_rejects_warehouse_from_another_branch(self):
        supplier = Supplier.objects.create(name="Supplier A")
        branch = Branch.objects.create(name="Main", code="MAIN")
        other_branch = Branch.objects.create(name="South", code="SOUTH")
        warehouse = Warehouse.objects.create(
            branch=other_branch,
            name="South Store",
            code="SOUTH",
        )
        form = SimplePurchaseReturnForm(data={
            "supplier": supplier.pk,
            "grn": "",
            "branch": branch.pk,
            "warehouse": warehouse.pk,
            "return_number": "RET-1",
            "reason": "Damaged goods",
            "return_date": "2026-12-27",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("warehouse", form.errors)


class SimpleCustomerViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="customers@test.com",
            password="TestPass123!",
        )
        self.branch = Branch.objects.create(name="Main", code="MAIN")
        self.user.default_branch = self.branch
        self.user.save()
        self.client.force_login(self.user)

    def test_customer_list_and_form_render(self):
        customer = Customer.objects.create(
            name="John Moyo",
            phone="0771234567",
            branch=self.branch,
        )

        list_response = self.client.get(reverse("webui:simple_customers"), {
            "q": "0771234567",
        })
        form_response = self.client.get(reverse("webui:simple_customer_add"))
        edit_response = self.client.get(
            reverse("webui:simple_customer_edit", kwargs={"pk": customer.pk})
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "John Moyo")
        self.assertContains(list_response, "1 customer")
        self.assertEqual(form_response.status_code, 200)
        self.assertEqual(form_response.context["form"]["branch"].value(), self.branch.pk)
        self.assertEqual(edit_response.status_code, 200)

    def test_customer_create_saves_and_redirects(self):
        response = self.client.post(reverse("webui:simple_customer_add"), {
            "name": "Moyo Farms",
            "customer_type": Customer.TYPE_WHOLESALE,
            "phone": "0770000000",
            "email": "",
            "address": "",
            "credit_limit": "500.00",
            "branch": self.branch.pk,
            "is_active": "on",
        })

        self.assertRedirects(response, reverse("webui:simple_customers"))
        customer = Customer.objects.get(name="Moyo Farms")
        self.assertEqual(customer.branch, self.branch)


class SimpleExpenseViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="expenses@test.com",
            password="TestPass123!",
        )
        self.branch = Branch.objects.create(name="Main", code="MAIN")
        self.user.default_branch = self.branch
        self.user.save()
        self.expense_account = Account.objects.create(
            code="6000",
            name="Rent",
            account_type=Account.TYPE_EXPENSE,
        )
        self.cash_account = Account.objects.create(
            code="1000",
            name="Cash",
            account_type=Account.TYPE_ASSET,
        )
        self.client.force_login(self.user)

    def test_expense_pages_render(self):
        list_response = self.client.get(reverse("webui:simple_expenses"))
        form_response = self.client.get(reverse("webui:simple_expense_add"))

        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "No expenses yet")
        self.assertEqual(form_response.status_code, 200)
        self.assertContains(form_response, "What was this expense for?")

    def test_expense_create_posts_balanced_journal_entry(self):
        response = self.client.post(reverse("webui:simple_expense_add"), {
            "date": "2026-12-25",
            "description": "Shop rent",
            "amount": "125.00",
            "account": self.expense_account.pk,
            "paid_from": self.cash_account.pk,
            "branch": self.branch.pk,
            "reference": "RENT-01",
        })

        self.assertRedirects(response, reverse("webui:simple_expenses"))
        expense = Expense.objects.get(description="Shop rent")
        self.assertEqual(expense.recorded_by, self.user)
        self.assertIsNotNone(expense.journal_entry)
        entry = JournalEntry.objects.get(pk=expense.journal_entry_id)
        self.assertEqual(entry.total_debit, entry.total_credit)
