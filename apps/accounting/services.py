"""
Accounting service layer — double-entry posting.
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
    account = getattr(settings_obj, field_name, None)
    if not account:
        raise MissingAccountMappingError(
            f"BusinessSettings.{field_name} is not configured."
        )
    return account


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
    if not lines:
        raise ValueError("Journal entry needs at least one line.")

    total_debit = sum(
        (Decimal(line.get("debit", 0)) for line in lines),
        Decimal("0.00"),
    )
    total_credit = sum(
        (Decimal(line.get("credit", 0)) for line in lines),
        Decimal("0.00"),
    )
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
def reverse_journal_entry(
    entry: JournalEntry,
    *,
    user=None,
    reason: str = "",
) -> JournalEntry:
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
            debit=line.credit,
            credit=line.debit,
            description=f"Reversal: {line.description}",
        )
    entry.status = JournalEntry.STATUS_REVERSED
    entry.save(update_fields=["status"])
    return reversal


@transaction.atomic
def post_sale_journal(sale, business_settings, user=None):
    if sale.status in (sale.STATUS_HELD, sale.STATUS_CANCELLED):
        return None, f"Sale with status '{sale.status}' cannot be posted."

    if JournalEntry.objects.filter(
        reference_type="Sale",
        reference_id=sale.sale_number,
    ).exists():
        return None, "already_posted"

    try:
        cash_acc = _get_mapping_account(business_settings, "cash_account")
        bank_acc = _get_mapping_account(business_settings, "bank_account")
        ar_acc = _get_mapping_account(business_settings, "accounts_receivable")
        sales_acc = _get_mapping_account(business_settings, "sales_income_account")
        vat_acc = _get_mapping_account(business_settings, "vat_output_account")
        cogs_acc = _get_mapping_account(business_settings, "cogs_account")
        inv_acc = _get_mapping_account(business_settings, "inventory_account")
    except MissingAccountMappingError as exc:
        return None, str(exc)

    lines = []
    paid_cash = Decimal("0.00")
    paid_bank = Decimal("0.00")
    paid_other = Decimal("0.00")
    paid_credit = Decimal("0.00")

    for payment in sale.payments.all():
        if payment.method == "cash":
            paid_cash += payment.amount
        elif payment.method in ("bank", "card"):
            paid_bank += payment.amount
        elif payment.method == "credit":
            paid_credit += payment.amount
        else:
            paid_other += payment.amount

    if paid_cash > 0:
        lines.append({
            "account": cash_acc,
            "debit": paid_cash,
            "credit": 0,
            "description": f"Cash for {sale.sale_number}",
        })
    if paid_other > 0:
        lines.append({
            "account": cash_acc,
            "debit": paid_other,
            "credit": 0,
            "description": f"Mobile money for {sale.sale_number}",
        })
    if paid_bank > 0:
        lines.append({
            "account": bank_acc,
            "debit": paid_bank,
            "credit": 0,
            "description": f"Bank/Card for {sale.sale_number}",
        })

    outstanding = max(sale.total - sale.paid_total, Decimal("0.00"))
    accounts_receivable = paid_credit + outstanding
    if accounts_receivable > 0:
        lines.append({
            "account": ar_acc,
            "debit": accounts_receivable,
            "credit": 0,
            "description": f"Credit sale balance {sale.sale_number}",
        })
    if sale.change_due > 0:
        lines.append({
            "account": cash_acc,
            "debit": 0,
            "credit": sale.change_due,
            "description": f"Change given for {sale.sale_number}",
        })

    net_sales = sale.total - sale.tax_total
    if net_sales > 0:
        lines.append({
            "account": sales_acc,
            "debit": 0,
            "credit": net_sales,
            "description": f"Sales income {sale.sale_number}",
        })
    if sale.tax_total > 0:
        lines.append({
            "account": vat_acc,
            "debit": 0,
            "credit": sale.tax_total,
            "description": f"VAT on {sale.sale_number}",
        })

    cogs_total = sum(
        (
            (line.unit_cost or Decimal("0")) * line.quantity
            for line in sale.lines.all()
        ),
        Decimal("0.00"),
    )
    if cogs_total > 0:
        lines.append({
            "account": cogs_acc,
            "debit": cogs_total,
            "credit": 0,
            "description": f"COGS {sale.sale_number}",
        })
        lines.append({
            "account": inv_acc,
            "debit": 0,
            "credit": cogs_total,
            "description": f"Inventory reduction {sale.sale_number}",
        })

    if not lines:
        return None, "nothing_to_post"
    try:
        entry = post_journal_entry(
            date=sale.created_at.date(),
            description=f"Sale {sale.sale_number}",
            lines=lines,
            reference_type="Sale",
            reference_id=sale.sale_number,
            branch=sale.branch,
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)


@transaction.atomic
def post_sale_return_journal(sale_return, business_settings, user=None):
    if JournalEntry.objects.filter(
        reference_type="SaleReturn",
        reference_id=sale_return.return_number,
    ).exists():
        return None, "already_posted"

    try:
        cash_acc = _get_mapping_account(business_settings, "cash_account")
        ar_acc = _get_mapping_account(business_settings, "accounts_receivable")
        sales_acc = _get_mapping_account(business_settings, "sales_income_account")
        vat_acc = _get_mapping_account(business_settings, "vat_output_account")
        cogs_acc = _get_mapping_account(business_settings, "cogs_account")
        inv_acc = _get_mapping_account(business_settings, "inventory_account")
    except MissingAccountMappingError as exc:
        return None, str(exc)

    lines = []
    total_refund = Decimal("0.00")
    total_restock_cost = Decimal("0.00")
    tax_refund = Decimal("0.00")

    for return_line in sale_return.lines.all():
        original = return_line.original_sale_line
        total_refund += return_line.line_total
        tax_rate = original.tax_rate or Decimal("0.00")
        if tax_rate > 0:
            net_part = return_line.line_total / (
                Decimal("1") + tax_rate / Decimal("100")
            )
            tax_refund += return_line.line_total - net_part
        if return_line.restock:
            total_restock_cost += (
                (original.unit_cost or Decimal("0"))
                * return_line.quantity
            )

    net_refund = total_refund - tax_refund
    if net_refund > 0:
        lines.append({
            "account": sales_acc,
            "debit": net_refund,
            "credit": 0,
            "description": f"Return {sale_return.return_number}",
        })
    if tax_refund > 0:
        lines.append({
            "account": vat_acc,
            "debit": tax_refund,
            "credit": 0,
            "description": f"VAT reversal {sale_return.return_number}",
        })

    if sale_return.refund_method == "refund":
        lines.append({
            "account": cash_acc,
            "debit": 0,
            "credit": total_refund,
            "description": f"Refund {sale_return.return_number}",
        })
    else:
        lines.append({
            "account": ar_acc,
            "debit": 0,
            "credit": total_refund,
            "description": f"Credit to customer {sale_return.return_number}",
        })

    if total_restock_cost > 0:
        lines.append({
            "account": inv_acc,
            "debit": total_restock_cost,
            "credit": 0,
            "description": f"Restock {sale_return.return_number}",
        })
        lines.append({
            "account": cogs_acc,
            "debit": 0,
            "credit": total_restock_cost,
            "description": f"COGS reversal {sale_return.return_number}",
        })

    if not lines:
        return None, "nothing_to_post"
    try:
        entry = post_journal_entry(
            date=sale_return.created_at.date(),
            description=f"Sale Return {sale_return.return_number}",
            lines=lines,
            reference_type="SaleReturn",
            reference_id=sale_return.return_number,
            branch=sale_return.original_sale.branch,
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)


@transaction.atomic
def post_grn_journal(grn, business_settings, user=None):
    if not grn.stock_applied:
        return None, "GRN stock must be applied before posting it to the ledger."

    if JournalEntry.objects.filter(
        reference_type="GoodsReceivedNote",
        reference_id=grn.grn_number,
    ).exists():
        return None, "already_posted"

    try:
        inv_acc = _get_mapping_account(business_settings, "inventory_account")
        ap_acc = _get_mapping_account(business_settings, "accounts_payable")
    except MissingAccountMappingError as exc:
        return None, str(exc)

    total = sum(
        (
            (line.unit_cost or Decimal("0")) * line.quantity
            for line in grn.lines.all()
        ),
        Decimal("0.00"),
    )
    if total <= 0:
        return None, "nothing_to_post"

    try:
        entry = post_journal_entry(
            date=grn.received_date,
            description=f"Goods Received {grn.grn_number}",
            lines=[
                {
                    "account": inv_acc,
                    "debit": total,
                    "credit": 0,
                    "description": f"Inventory received {grn.grn_number}",
                },
                {
                    "account": ap_acc,
                    "debit": 0,
                    "credit": total,
                    "description": f"Supplier payable {grn.grn_number}",
                },
            ],
            reference_type="GoodsReceivedNote",
            reference_id=grn.grn_number,
            branch=grn.branch,
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)


@transaction.atomic
def post_supplier_payment_journal(payment, business_settings, user=None):
    if JournalEntry.objects.filter(
        reference_type="SupplierPayment",
        reference_id=str(payment.pk),
    ).exists():
        return None, "already_posted"

    try:
        ap_acc = _get_mapping_account(business_settings, "accounts_payable")
        cash_acc = _get_mapping_account(business_settings, "cash_account")
        bank_acc = _get_mapping_account(business_settings, "bank_account")
    except MissingAccountMappingError as exc:
        return None, str(exc)

    credit_acc = (
        bank_acc
        if payment.method in ("bank", "card")
        else cash_acc
    )
    try:
        entry = post_journal_entry(
            date=payment.payment_date,
            description=f"Supplier Payment {payment.supplier.name}",
            lines=[
                {
                    "account": ap_acc,
                    "debit": payment.amount,
                    "credit": 0,
                    "description": f"Pay supplier {payment.supplier.name}",
                },
                {
                    "account": credit_acc,
                    "debit": 0,
                    "credit": payment.amount,
                    "description": f"Payment ref {payment.reference or payment.pk}",
                },
            ],
            reference_type="SupplierPayment",
            reference_id=str(payment.pk),
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)


@transaction.atomic
def post_customer_payment_journal(payment, business_settings, user=None):
    if JournalEntry.objects.filter(
        reference_type="CustomerPayment",
        reference_id=str(payment.pk),
    ).exists():
        return None, "already_posted"

    try:
        ar_acc = _get_mapping_account(business_settings, "accounts_receivable")
        credit_acc = _get_mapping_account(
            business_settings,
            "bank_account" if payment.method in ("bank", "card") else "cash_account",
        )
    except MissingAccountMappingError as exc:
        return None, str(exc)

    try:
        entry = post_journal_entry(
            date=payment.payment_date,
            description=f"Customer payment — {payment.customer.name}",
            lines=[
                {
                    "account": credit_acc,
                    "debit": payment.amount,
                    "credit": 0,
                    "description": f"Payment received ({payment.method})",
                },
                {
                    "account": ar_acc,
                    "debit": 0,
                    "credit": payment.amount,
                    "description": f"AR settled — {payment.customer.name}",
                },
            ],
            reference_type="CustomerPayment",
            reference_id=str(payment.pk),
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)


@transaction.atomic
def post_expense(expense: Expense, business_settings, user=None):
    if expense.journal_entry_id:
        return expense.journal_entry, None
    try:
        entry = post_journal_entry(
            date=expense.date,
            description=f"Expense: {expense.description}",
            lines=[
                {
                    "account": expense.account,
                    "debit": expense.amount,
                    "credit": 0,
                    "description": expense.description,
                },
                {
                    "account": expense.paid_from,
                    "debit": 0,
                    "credit": expense.amount,
                    "description": f"Paid from {expense.paid_from.name}",
                },
            ],
            reference_type="Expense",
            reference_id=str(expense.pk),
            branch=expense.branch,
            user=user,
        )
        return entry, None
    except (UnbalancedEntryError, ValueError) as exc:
        return None, str(exc)
