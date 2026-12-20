"""
Accounting service layer.
- Ensures every posted journal entry balances.
- Auto-generates JE numbers.
- Provides high-level posting helpers for sales, purchases, payments, returns.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import Account, Expense, JournalEntry, JournalLine


class UnbalancedEntryError(Exception):
    pass


class MissingAccountMappingError(Exception):
    pass


def _next_entry_number() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    prefix = f"JE{today}-"
    last = (
        JournalEntry.objects.filter(entry_number__startswith=prefix)
        .aggregate(m=Max("entry_number"))["m"]
    )
    seq = int(last.split("-")[-1]) + 1 if last else 1
    return f"{prefix}{seq:05d}"


def _get_mapping_account(settings_obj, field_name: str) -> Account:
    acc = getattr(settings_obj, field_name, None)
    if not acc:
        raise MissingAccountMappingError(
            f"BusinessSettings.{field_name} is not configured. "
            "Please select the required accounts in Business Settings."
        )
    return acc


@transaction.atomic
def post_journal_entry(
    *,
    date,
    description: str,
    lines: list[dict],
    reference_type: str = "",
    reference_id: str = "",
    branch=None,
    user=None,
) -> JournalEntry:
    """
    lines: [{"account": Account, "debit": Decimal, "credit": Decimal,
             "description": "..."}]
    """
    if not lines:
        raise ValueError("Journal entry needs at least one line.")

    total_debit = sum((Decimal(l.get("debit", 0)) for l in lines), Decimal("0.00"))
    total_credit = sum((Decimal(l.get("credit", 0)) for l in lines), Decimal("0.00"))

    if total_debit != total_credit:
        raise UnbalancedEntryError(
            f"Entry unbalanced: Dr {total_debit} != Cr {total_credit}"
        )
    if total_debit <= 0:
        raise ValueError("Journal entry total must be greater than zero.")

    entry = JournalEntry.objects.create(
        entry_number=_next_entry_number(),
        date=date,
        description=description,
        reference_type=reference_type,
        reference_id=reference_id,
        branch=branch,
        status=JournalEntry.STATUS_POSTED,
        created_by=user,
        posted_at=timezone.now(),
    )

    for line in lines:
        JournalLine.objects.create(
            entry=entry,
            account=line["account"],
            debit=Decimal(line.get("debit", 0)),
            credit=Decimal(line.get("credit", 0)),
            description=line.get("description", ""),
        )

    return entry


@transaction.atomic
def reverse_journal_entry(entry: JournalEntry, *, user=None, reason: str = "") -> JournalEntry:
    if entry.status != JournalEntry.STATUS_POSTED:
        raise ValueError("Only posted entries can be reversed.")

    reversal = JournalEntry.objects.create(
        entry_number=_next_entry_number(),
        date=timezone.localdate(),
        description=f"Reversal of {entry.entry_number}: {reason}".strip(),
        reference_type=entry.reference_type,
        reference_id=entry.reference_id,
        branch=entry.branch,
        status=JournalEntry.STATUS_POSTED,
        created_by=user,
        posted_at=timezone.now(),
        reversal_of=entry,
    )
    for line in entry.lines.all():
        JournalLine.objects.create(
            entry=reversal,
            account=line.account,
            debit=line.credit,   # swapped
            credit=line.debit,   # swapped
            description=f"Reversal: {line.description}",
        )
    entry.status = JournalEntry.STATUS_REVERSED
    entry.save(update_fields=["status"])
    return reversal


@transaction.atomic
def post_sale_journal(sale, business_settings, user=None) -> JournalEntry | None:
    """
    Dr Cash/Bank/AR, Cr Sales Income, Cr VAT Payable (if tax > 0);
    Dr COGS, Cr Inventory for cost of goods sold.
    """
    cash_acc = _get_mapping_account(business_settings, "cash_account")
    ar_acc = _get_mapping_account(business_settings, "accounts_receivable")
    sales_acc = _get_mapping_account(business_settings, "sales_income_account")
    vat_acc = _get_mapping_account(business_settings, "vat_output_account")
    cogs_acc = _get_mapping_account(business_settings, "cogs_account")
    inv_acc = _get_mapping_account(business_settings, "inventory_account")

    lines = []

    # Revenue side
    cash_or_ar = Decimal("0.00")
    if sale.paid_total and sale.paid_total > 0:
        lines.append({"account": cash_acc, "debit": sale.paid_total, "credit": 0})
    outstanding = sale.total - sale.paid_total
    if outstanding > 0:
        lines.append({"account": ar_acc, "debit": outstanding, "credit": 0})

    net_sales = sale.total - sale.tax_total
    lines.append({"account": sales_acc, "debit": 0, "credit": net_sales})
    if sale.tax_total > 0:
        lines.append({"account": vat_acc, "debit": 0, "credit": sale.tax_total})

    # COGS side
    cogs_total = Decimal("0.00")
    for line in sale.lines.all():
        cogs_total += (line.unit_cost or Decimal("0")) * line.quantity
    if cogs_total > 0:
        lines.append({"account": cogs_acc, "debit": cogs_total, "credit": 0})
        lines.append({"account": inv_acc, "debit": 0, "credit": cogs_total})

    if not lines:
        return None

    return post_journal_entry(
        date=sale.created_at.date(),
        description=f"Sale {sale.sale_number}",
        lines=lines,
        reference_type="Sale",
        reference_id=sale.sale_number,
        branch=sale.branch,
        user=user,
    )


@transaction.atomic
def post_expense(expense: Expense, business_settings, user=None) -> JournalEntry:
    """
    Dr Expense account, Cr Cash/Bank account.
    """
    return post_journal_entry(
        date=expense.date,
        description=f"Expense: {expense.description}",
        lines=[
            {"account": expense.account, "debit": expense.amount, "credit": 0},
            {"account": expense.paid_from, "debit": 0, "credit": expense.amount},
        ],
        reference_type="Expense",
        reference_id=str(expense.pk),
        branch=expense.branch,
        user=user,
    )