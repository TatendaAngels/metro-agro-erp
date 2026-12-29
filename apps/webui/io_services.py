"""
Import and export helpers for Metro Agro Hardware ERP.
Uses the standard CSV library and openpyxl for Excel workbooks.
"""
import csv
import io
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from openpyxl import Workbook

from apps.core.models import Category, UnitOfMeasure
from apps.customers.models import Customer
from apps.inventory.models import Product, StockMovement
from apps.sales.models import Sale


PRODUCT_IMPORT_HEADERS = [
    "name",
    "item_code",
    "category",
    "unit",
    "selling_price",
    "purchase_price",
    "opening_stock",
    "reorder_level",
    "description",
]


def validate_product_rows(rows):
    """
    Validate product import dictionaries.

    Returns (valid_rows, errors). Error row numbers account for the header row.
    """
    valid_rows = []
    errors = []

    categories = {category.name.lower(): category for category in Category.objects.all()}
    units = {unit.code.lower(): unit for unit in UnitOfMeasure.objects.all()}
    units_by_name = {
        unit.name.lower(): unit for unit in UnitOfMeasure.objects.all()
    }
    existing_codes = {
        product.sku.lower() for product in Product.objects.only("sku")
    }
    seen_codes = set()

    def text(value):
        return str(value).strip() if value is not None else ""

    for row_number, row in enumerate(rows, start=2):
        row_errors = []
        name = text(row.get("name"))
        code = text(row.get("item_code"))
        category_name = text(row.get("category"))
        unit_identifier = text(row.get("unit")).lower()
        selling_raw = text(row.get("selling_price"))
        purchase_raw = text(row.get("purchase_price"))
        opening_raw = text(row.get("opening_stock"))
        reorder_raw = text(row.get("reorder_level"))
        description = text(row.get("description"))

        if not name:
            row_errors.append("Name is required.")

        category = categories.get(category_name.lower()) if category_name else None
        if not category:
            row_errors.append(
                f"Category '{category_name}' not found. Create it first or fix the spelling."
            )

        unit = units.get(unit_identifier) or units_by_name.get(unit_identifier)
        if not unit:
            row_errors.append(
                f"Unit '{unit_identifier}' not found. Use codes like kg, bag, pc, L."
            )

        def parse_decimal(raw, label, required=False):
            if not raw:
                if required:
                    row_errors.append(f"{label} is required.")
                return Decimal("0")
            try:
                value = Decimal(raw)
            except InvalidOperation:
                row_errors.append(f"{label} '{raw}' is not a valid number.")
                return Decimal("0")
            if not value.is_finite():
                row_errors.append(f"{label} must be a finite number.")
                return Decimal("0")
            return value

        selling = parse_decimal(selling_raw, "Selling price", required=True)
        purchase = parse_decimal(purchase_raw, "Purchase price")
        opening = parse_decimal(opening_raw, "Opening stock")
        reorder = parse_decimal(reorder_raw, "Reorder level")

        if code:
            normalized_code = code.lower()
            if normalized_code in existing_codes:
                row_errors.append(f"Item code '{code}' already exists.")
            if normalized_code in seen_codes:
                row_errors.append(f"Item code '{code}' is duplicated inside this file.")
            seen_codes.add(normalized_code)

        if selling < 0:
            row_errors.append("Selling price cannot be negative.")
        if purchase < 0:
            row_errors.append("Purchase price cannot be negative.")
        if opening < 0:
            row_errors.append("Opening stock cannot be negative.")
        if reorder < 0:
            row_errors.append("Reorder level cannot be negative.")

        if row_errors:
            errors.append({
                "row": row_number,
                "code": code,
                "name": name,
                "errors": row_errors,
            })
        else:
            valid_rows.append({
                "name": name,
                "item_code": code,
                "category": category,
                "unit": unit,
                "selling_price": selling,
                "purchase_price": purchase,
                "opening_stock": opening,
                "reorder_level": reorder,
                "description": description,
                "row": row_number,
            })

    return valid_rows, errors


@transaction.atomic
def import_products_from_valid_rows(valid_rows, user):
    """
    Create validated products and ledger opening stock when a warehouse exists.
    Returns (created_count, skipped_stock_count).
    """
    from apps.inventory.services import receive_stock

    branch = getattr(user, "default_branch", None)
    warehouse = branch.warehouses.filter(is_active=True).first() if branch else None

    created = 0
    skipped_stock = 0

    for row in valid_rows:
        code = row["item_code"] or f"P-{uuid.uuid4().hex[:8].upper()}"
        product = Product.objects.create(
            name=row["name"],
            sku=code,
            category=row["category"],
            unit=row["unit"],
            selling_price=row["selling_price"],
            purchase_price=row["purchase_price"],
            reorder_level=row["reorder_level"],
            description=row["description"],
            stock_on_hand=Decimal("0"),
            status=Product.STATUS_ACTIVE,
            track_batch=False,
            track_expiry=False,
            tax_rate=Decimal("0"),
        )
        created += 1

        if row["opening_stock"] > 0:
            if warehouse:
                receive_stock(
                    product=product,
                    branch=branch,
                    warehouse=warehouse,
                    quantity=row["opening_stock"],
                    unit_cost=product.purchase_price,
                    movement_type=StockMovement.TYPE_OPENING,
                    reason="Opening stock imported from CSV",
                    user=user,
                )
            else:
                skipped_stock += 1

    return created, skipped_stock


def export_products_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "name", "item_code", "barcode", "category", "unit",
        "selling_price", "purchase_price", "stock_on_hand", "reorder_level", "status",
    ])
    for product in Product.objects.select_related("category", "unit").order_by("name"):
        writer.writerow([
            product.name,
            product.sku,
            product.barcode or "",
            product.category.name,
            product.unit.code,
            f"{product.selling_price:.2f}",
            f"{product.purchase_price:.2f}",
            f"{product.stock_on_hand:.3f}",
            f"{product.reorder_level:.3f}",
            product.get_status_display(),
        ])
    return output.getvalue()


def export_customers_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "name", "type", "phone", "email", "address", "credit_limit", "is_active",
    ])
    for customer in Customer.objects.all().order_by("name"):
        writer.writerow([
            customer.name,
            customer.get_customer_type_display(),
            customer.phone,
            customer.email,
            customer.address,
            f"{customer.credit_limit:.2f}",
            "Yes" if customer.is_active else "No",
        ])
    return output.getvalue()


def export_stock_movements_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "when", "product", "item_code", "type", "quantity", "warehouse", "reason",
    ])
    movements = StockMovement.objects.select_related(
        "product", "warehouse"
    ).order_by("-created_at")[:1000]
    for movement in movements:
        writer.writerow([
            movement.created_at.strftime("%Y-%m-%d %H:%M"),
            movement.product.name,
            movement.product.sku,
            movement.get_movement_type_display(),
            f"{movement.quantity:.3f}",
            movement.warehouse.name,
            movement.reason or "",
        ])
    return output.getvalue()


def export_sales_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "sale_number", "date", "cashier", "customer", "status",
        "subtotal", "tax", "total", "paid", "currency",
    ])
    sales = Sale.objects.select_related(
        "cashier", "customer"
    ).order_by("-created_at")[:1000]
    for sale in sales:
        writer.writerow([
            sale.sale_number,
            sale.created_at.strftime("%Y-%m-%d %H:%M"),
            sale.cashier.email if sale.cashier else "",
            sale.customer.name if sale.customer else "Walk-in",
            sale.get_status_display(),
            f"{sale.subtotal:.2f}",
            f"{sale.tax_total:.2f}",
            f"{sale.total:.2f}",
            f"{sale.paid_total:.2f}",
            sale.currency,
        ])
    return output.getvalue()


def export_workbook_xlsx():
    workbook = Workbook()

    products_sheet = workbook.active
    products_sheet.title = "Products"
    products_sheet.append([
        "Name", "Item Code", "Barcode", "Category", "Unit",
        "Selling Price", "Purchase Price", "Stock", "Reorder Level", "Status",
    ])
    products = Product.objects.select_related(
        "category", "unit"
    ).order_by("name")
    for product in products:
        products_sheet.append([
            product.name,
            product.sku,
            product.barcode or "",
            product.category.name,
            product.unit.code,
            float(product.selling_price),
            float(product.purchase_price),
            float(product.stock_on_hand),
            float(product.reorder_level),
            product.get_status_display(),
        ])

    sales_sheet = workbook.create_sheet("Sales")
    sales_sheet.append([
        "Sale No", "Date", "Cashier", "Customer", "Status",
        "Subtotal", "Tax", "Total", "Paid", "Currency",
    ])
    sales = Sale.objects.select_related(
        "cashier", "customer"
    ).order_by("-created_at")[:2000]
    for sale in sales:
        sales_sheet.append([
            sale.sale_number,
            sale.created_at.strftime("%Y-%m-%d %H:%M"),
            sale.cashier.email if sale.cashier else "",
            sale.customer.name if sale.customer else "Walk-in",
            sale.get_status_display(),
            float(sale.subtotal),
            float(sale.tax_total),
            float(sale.total),
            float(sale.paid_total),
            sale.currency,
        ])

    movements_sheet = workbook.create_sheet("Stock Movements")
    movements_sheet.append([
        "Date", "Product", "Code", "Type", "Qty", "Warehouse", "Reason",
    ])
    movements = StockMovement.objects.select_related(
        "product", "warehouse"
    ).order_by("-created_at")[:2000]
    for movement in movements:
        movements_sheet.append([
            movement.created_at.strftime("%Y-%m-%d %H:%M"),
            movement.product.name,
            movement.product.sku,
            movement.get_movement_type_display(),
            float(movement.quantity),
            movement.warehouse.name,
            movement.reason or "",
        ])

    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer


STOCK_UPDATE_HEADERS = [
    "item_code",
    "quantity_added",
    "unit_cost",
    "batch_number",
    "expiry_date",
    "note",
]


def export_current_stock_csv():
    """Export current products with their item code and stock for re-import."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["item_code", "product_name", "current_stock", "unit"])
    products = Product.objects.select_related("unit").order_by("name")
    for product in products:
        writer.writerow([
            product.sku,
            product.name,
            f"{product.stock_on_hand:.3f}",
            product.unit.code,
        ])
    return output.getvalue()


def validate_stock_update_rows(rows):
    """
    Validate additive stock updates by item code.

    Returns (valid_rows, errors), with source row numbers including the header.
    """
    from datetime import datetime

    valid_rows = []
    errors = []
    products_by_code = {}
    ambiguous_codes = set()
    products = Product.objects.filter(
        status=Product.STATUS_ACTIVE
    ).only("id", "sku", "stock_on_hand", "purchase_price", "track_batch", "track_expiry")
    for product in products:
        code = product.sku.strip().lower()
        if code in products_by_code:
            ambiguous_codes.add(code)
        products_by_code[code] = product

    def text(value):
        return str(value).strip() if value is not None else ""

    def parse_decimal(raw, label, row_errors, *, required, max_digits, decimal_places):
        if not raw:
            if required:
                row_errors.append(f"{label} is required.")
            return Decimal("0")
        try:
            value = Decimal(raw)
        except (InvalidOperation, ValueError):
            row_errors.append(f"{label} '{raw}' is not a valid number.")
            return Decimal("0")
        if not value.is_finite():
            row_errors.append(f"{label} must be a finite number.")
            return Decimal("0")

        exponent = value.as_tuple().exponent
        decimals = max(-exponent, 0)
        whole_digits = max(len(value.as_tuple().digits) + exponent, 0)
        if decimals > decimal_places or whole_digits > max_digits - decimal_places:
            row_errors.append(
                f"{label} must fit in {max_digits} digits with at most "
                f"{decimal_places} decimal places."
            )
        return value

    for idx, row in enumerate(rows, start=2):
        row_errors = []
        if not isinstance(row, dict):
            errors.append({
                "row": idx,
                "code": "",
                "errors": ["Row must contain named columns."],
            })
            continue

        code_raw = text(row.get("item_code"))
        qty_raw = text(row.get("quantity_added"))
        cost_raw = text(row.get("unit_cost"))
        batch = text(row.get("batch_number"))
        expiry_raw = text(row.get("expiry_date"))
        note = text(row.get("note"))

        if not any((code_raw, qty_raw, cost_raw, batch, expiry_raw, note)):
            continue

        if not code_raw:
            row_errors.append("Item code is required.")
        normalized_code = code_raw.lower()
        product = products_by_code.get(normalized_code) if code_raw else None
        if code_raw and normalized_code in ambiguous_codes:
            row_errors.append(f"Item code '{code_raw}' matches multiple products.")
        elif code_raw and not product:
            row_errors.append(f"Item code '{code_raw}' not found among active products.")

        quantity = parse_decimal(
            qty_raw,
            "quantity_added",
            row_errors,
            required=True,
            max_digits=18,
            decimal_places=3,
        )
        if quantity <= 0:
            row_errors.append("quantity_added must be greater than 0.")

        unit_cost = parse_decimal(
            cost_raw,
            "unit_cost",
            row_errors,
            required=False,
            max_digits=18,
            decimal_places=6,
        )
        if unit_cost < 0:
            row_errors.append("unit_cost cannot be negative.")

        expiry = None
        if expiry_raw:
            for date_format in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                try:
                    expiry = datetime.strptime(expiry_raw, date_format).date()
                    break
                except ValueError:
                    continue
            if expiry is None:
                row_errors.append(
                    f"expiry_date '{expiry_raw}' is not a valid date (use YYYY-MM-DD)."
                )

        if len(batch) > 80:
            row_errors.append("batch_number must be 80 characters or fewer.")
        if product and product.track_batch and not batch:
            row_errors.append(f"Product '{product.sku}' requires a batch_number.")
        if product and product.track_expiry and not expiry:
            row_errors.append(f"Product '{product.sku}' requires an expiry_date.")

        current = product.stock_on_hand or Decimal("0") if product else Decimal("0")
        new_stock = current + quantity
        if product and not row_errors:
            stock_errors = []
            parse_decimal(
                str(new_stock),
                "new stock total",
                stock_errors,
                required=True,
                max_digits=18,
                decimal_places=3,
            )
            row_errors.extend(stock_errors)

        if row_errors:
            errors.append({
                "row": idx,
                "code": code_raw,
                "errors": row_errors,
            })
        else:
            valid_rows.append({
                "product": product,
                "quantity_added": quantity,
                "unit_cost": unit_cost if unit_cost > 0 else product.purchase_price,
                "batch_number": batch,
                "expiry_date": expiry,
                "note": note,
                "row": idx,
                "current_stock": current,
                "new_stock": new_stock,
            })

    return valid_rows, errors


@transaction.atomic
def import_stock_update_rows(valid_rows, user):
    """Apply additive stock updates through the inventory receiving service."""
    from apps.inventory.services import receive_stock

    branch = getattr(user, "default_branch", None)
    warehouse = (
        branch.warehouses.filter(is_active=True).first()
        if branch else None
    )
    if not warehouse:
        raise ValueError("No active warehouse configured for your default branch.")

    applied = 0
    for row in valid_rows:
        note = row["note"]
        receive_stock(
            product=row["product"],
            branch=branch,
            warehouse=warehouse,
            quantity=row["quantity_added"],
            unit_cost=row["unit_cost"],
            movement_type=StockMovement.TYPE_RECEIPT,
            batch_number=row["batch_number"] or "",
            expiry_date=row["expiry_date"],
            reason=f"CSV stock import: {note}".rstrip(),
            reference_type="CSVStockImport",
            user=user,
        )
        applied += 1

    return applied


def read_uploaded_rows(uploaded_file):
    """Read CSV or XLSX uploads into normalized dictionaries."""
    filename = (getattr(uploaded_file, "name", "") or "").lower()
    if filename.endswith(".xlsx"):
        from datetime import date, datetime

        from openpyxl import load_workbook

        workbook = load_workbook(uploaded_file, read_only=True, data_only=True)
        try:
            worksheet = workbook.active
            rows_iter = worksheet.iter_rows(values_only=True)
            headers = [
                str(header).strip().lower() if header is not None else ""
                for header in next(rows_iter, [])
            ]
            result = []
            for values in rows_iter:
                row = {}
                for index, header in enumerate(headers):
                    if not header:
                        continue
                    value = values[index] if index < len(values) else ""
                    if isinstance(value, (date, datetime)):
                        row[header] = value.strftime("%Y-%m-%d")
                    else:
                        row[header] = "" if value is None else str(value).strip()
                if any(row.values()):
                    result.append(row)
            return result
        finally:
            workbook.close()

    decoded = uploaded_file.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(decoded))
    rows = []
    for row_number, row in enumerate(reader, start=2):
        if row.get(None):
            raise ValueError(f"CSV row {row_number} has more values than the header.")
        cleaned = {
            (key or "").strip().lower(): value.strip() if value is not None else ""
            for key, value in row.items()
        }
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


CUSTOMER_IMPORT_HEADERS = [
    "name", "customer_type", "phone", "email", "address",
    "credit_limit", "branch_code", "is_active",
]

SUPPLIER_IMPORT_HEADERS = [
    "name", "contact_person", "phone", "email", "address",
    "tax_number", "payment_terms_days", "is_active",
]


def validate_customer_rows(rows):
    from apps.core.models import Branch
    from apps.customers.models import Customer

    branches = {branch.code.lower(): branch for branch in Branch.objects.all()}
    valid = []
    errors = []

    for idx, row in enumerate(rows, start=2):
        row_errors = []
        name = (row.get("name") or "").strip()
        ctype = (row.get("customer_type") or "retail").strip().lower()
        phone = (row.get("phone") or "").strip()
        email = (row.get("email") or "").strip()
        address = (row.get("address") or "").strip()
        credit_raw = (row.get("credit_limit") or "0").strip()
        branch_code = (row.get("branch_code") or "").strip().lower()
        active_raw = (row.get("is_active") or "yes").strip().lower()

        if not name:
            row_errors.append("Name is required.")
        valid_types = [choice[0] for choice in Customer.TYPE_CHOICES]
        if ctype not in valid_types:
            row_errors.append(
                f"Customer type '{ctype}' invalid. Use: {', '.join(valid_types)}."
            )

        try:
            credit = Decimal(credit_raw or "0")
            if not credit.is_finite():
                raise InvalidOperation
            if credit < 0:
                row_errors.append("credit_limit cannot be negative.")
        except InvalidOperation:
            credit = Decimal("0")
            row_errors.append("credit_limit is not a valid number.")

        branch = branches.get(branch_code) if branch_code else None
        if branch_code and not branch:
            row_errors.append(f"branch_code '{branch_code}' not found.")

        is_active = active_raw in ("yes", "true", "1", "y")
        if row_errors:
            errors.append({"row": idx, "code": phone or name, "errors": row_errors})
        else:
            valid.append({
                "name": name,
                "customer_type": ctype,
                "phone": phone,
                "email": email,
                "address": address,
                "credit_limit": credit,
                "branch": branch,
                "is_active": is_active,
                "row": idx,
            })
    return valid, errors


def import_customer_rows(valid_rows):
    from apps.customers.models import Customer

    created = updated = 0
    for row in valid_rows:
        existing = Customer.objects.filter(phone=row["phone"]).first() if row["phone"] else None
        if existing:
            existing.name = row["name"]
            existing.customer_type = row["customer_type"]
            existing.email = row["email"]
            existing.address = row["address"]
            existing.credit_limit = row["credit_limit"]
            existing.branch = row["branch"]
            existing.is_active = row["is_active"]
            existing.save()
            updated += 1
        else:
            Customer.objects.create(
                name=row["name"],
                customer_type=row["customer_type"],
                phone=row["phone"],
                email=row["email"],
                address=row["address"],
                credit_limit=row["credit_limit"],
                branch=row["branch"],
                is_active=row["is_active"],
            )
            created += 1
    return created, updated


def validate_supplier_rows(rows):
    from apps.purchasing.models import Supplier

    valid = []
    errors = []
    for idx, row in enumerate(rows, start=2):
        row_errors = []
        name = (row.get("name") or "").strip()
        contact = (row.get("contact_person") or "").strip()
        phone = (row.get("phone") or "").strip()
        email = (row.get("email") or "").strip()
        address = (row.get("address") or "").strip()
        tax_number = (row.get("tax_number") or "").strip()
        terms_raw = (row.get("payment_terms_days") or "0").strip()
        active_raw = (row.get("is_active") or "yes").strip().lower()

        if not name:
            row_errors.append("Name is required.")
        if name and Supplier.objects.filter(name__iexact=name).exists():
            row_errors.append(f"Supplier '{name}' already exists.")

        try:
            terms = int(terms_raw or "0")
            if terms < 0:
                row_errors.append("payment_terms_days cannot be negative.")
        except ValueError:
            terms = 0
            row_errors.append("payment_terms_days is not a valid number.")

        is_active = active_raw in ("yes", "true", "1", "y")
        if row_errors:
            errors.append({"row": idx, "code": name, "errors": row_errors})
        else:
            valid.append({
                "name": name,
                "contact_person": contact,
                "phone": phone,
                "email": email,
                "address": address,
                "tax_number": tax_number,
                "payment_terms_days": terms,
                "is_active": is_active,
                "row": idx,
            })
    return valid, errors


def import_supplier_rows(valid_rows):
    from apps.purchasing.models import Supplier

    created = 0
    for row in valid_rows:
        Supplier.objects.create(
            name=row["name"],
            contact_person=row["contact_person"],
            phone=row["phone"],
            email=row["email"],
            address=row["address"],
            tax_number=row["tax_number"],
            payment_terms_days=row["payment_terms_days"],
            is_active=row["is_active"],
        )
        created += 1
    return created


def export_journal_entries_csv():
    from apps.accounting.models import JournalEntry

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "entry_number", "date", "description", "reference_type", "reference_id",
        "account_code", "account_name", "debit", "credit",
    ])
    entries = JournalEntry.objects.select_related("branch").prefetch_related(
        "lines__account"
    ).order_by("-date")[:2000]
    for entry in entries:
        for line in entry.lines.all():
            writer.writerow([
                entry.entry_number,
                entry.date.strftime("%Y-%m-%d"),
                entry.description,
                entry.reference_type,
                entry.reference_id,
                line.account.code,
                line.account.name,
                f"{line.debit:.2f}",
                f"{line.credit:.2f}",
            ])
    return output.getvalue()


def export_purchases_csv():
    from apps.purchasing.models import GoodsReceivedNote

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "grn_number", "date", "supplier", "warehouse",
        "product_code", "product_name", "quantity", "unit_cost", "line_total",
    ])
    grns = GoodsReceivedNote.objects.select_related(
        "supplier", "warehouse"
    ).prefetch_related("lines__product").order_by("-created_at")[:1000]
    for grn in grns:
        for line in grn.lines.all():
            total = (line.unit_cost or Decimal("0")) * line.quantity
            writer.writerow([
                grn.grn_number,
                grn.received_date.strftime("%Y-%m-%d"),
                grn.supplier.name if grn.supplier else "",
                grn.warehouse.name,
                line.product.sku,
                line.product.name,
                f"{line.quantity:.3f}",
                f"{line.unit_cost:.6f}",
                f"{total:.2f}",
            ])
    return output.getvalue()
