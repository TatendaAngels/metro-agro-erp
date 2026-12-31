from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounting.models import Account, JournalEntry, JournalLine


class JournalEntryViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="journal@test.com",
            password="TestPass123!",
        )
        self.client.force_login(self.user)

        debit_account = Account.objects.create(
            code="1001",
            name="Cash",
            account_type=Account.TYPE_ASSET,
        )
        credit_account = Account.objects.create(
            code="4001",
            name="Sales",
            account_type=Account.TYPE_INCOME,
        )
        self.entry = JournalEntry.objects.create(
            entry_number="JE-TEST-001",
            description="Test journal entry",
            reference_type="Sale",
            reference_id="SALE-001",
        )
        JournalLine.objects.create(
            entry=self.entry,
            account=debit_account,
            debit=Decimal("100.00"),
            description="Cash received",
        )
        JournalLine.objects.create(
            entry=self.entry,
            account=credit_account,
            credit=Decimal("100.00"),
            description="Sale income",
        )

    def test_journal_entry_detail_displays_entry_and_lines(self):
        response = self.client.get(
            reverse("webui:journal_entry_detail", kwargs={"pk": self.entry.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "JE-TEST-001")
        self.assertContains(response, "Cash")
        self.assertContains(response, "Sales")
        self.assertContains(response, "100.00")

    def test_journal_entry_print_displays_print_template(self):
        response = self.client.get(
            reverse("webui:journal_entry_print", kwargs={"pk": self.entry.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "JOURNAL ENTRY")
        self.assertContains(response, "JE-TEST-001")
