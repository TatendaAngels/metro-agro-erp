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
