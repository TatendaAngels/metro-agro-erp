import csv
from decimal import Decimal
from datetime import date
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.core.models import Branch, Category, UnitOfMeasure, Warehouse
from apps.inventory.models import Product, StockMovement
from apps.webui.io_services import (
    export_current_stock_csv,
    export_products_csv,
    export_workbook_xlsx,
    import_products_from_valid_rows,
    import_stock_update_rows,
    read_uploaded_rows,
    validate_product_rows,
    validate_stock_update_rows,
)


class ImportExportServiceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="import@test.com",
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

    def test_validate_product_rows_reports_invalid_and_duplicate_codes(self):
        rows = [
            {
                "name": "Maize Seed",
                "item_code": "SEED-01",
                "category": "Seeds",
                "unit": "kg",
                "selling_price": "12.00",
                "purchase_price": "8.00",
                "opening_stock": "3",
                "reorder_level": "1",
                "description": "",
            },
            {
                "name": "Another Seed",
                "item_code": "seed-01",
                "category": "Seeds",
                "unit": "kg",
                "selling_price": "not a price",
                "purchase_price": "8.00",
                "opening_stock": "0",
                "reorder_level": "1",
                "description": "",
            },
        ]

        valid_rows, errors = validate_product_rows(rows)

        self.assertEqual(len(valid_rows), 1)
        self.assertEqual(valid_rows[0]["category"], self.category)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["row"], 3)
        self.assertTrue(any("duplicated inside this file" in error for error in errors[0]["errors"]))
        self.assertTrue(any("not a valid number" in error for error in errors[0]["errors"]))

    def test_import_adds_opening_stock_through_inventory_ledger(self):
        valid_rows, errors = validate_product_rows([{
            "name": "Maize Seed",
            "item_code": "SEED-01",
            "category": "Seeds",
            "unit": "kg",
            "selling_price": "12.00",
            "purchase_price": "8.00",
            "opening_stock": "3.5",
            "reorder_level": "1",
            "description": "",
        }])
        self.assertFalse(errors)

        created, skipped_stock = import_products_from_valid_rows(
            valid_rows,
            self.user,
        )

        product = Product.objects.get(sku="SEED-01")
        movement = StockMovement.objects.get(product=product)
        self.assertEqual((created, skipped_stock), (1, 0))
        self.assertEqual(product.stock_on_hand, Decimal("3.500"))
        self.assertEqual(movement.quantity, Decimal("3.500"))
        self.assertEqual(movement.movement_type, StockMovement.TYPE_OPENING)
        self.assertEqual(movement.warehouse, self.warehouse)

    def test_product_csv_and_workbook_exports_have_expected_content(self):
        Product.objects.create(
            name="Maize Seed",
            sku="SEED-01",
            category=self.category,
            unit=self.unit,
            selling_price=Decimal("12.00"),
            purchase_price=Decimal("8.00"),
        )

        csv_rows = list(csv.reader(StringIO(export_products_csv())))
        workbook = load_workbook(BytesIO(export_workbook_xlsx().getvalue()))

        self.assertEqual(csv_rows[0][0:2], ["name", "item_code"])
        self.assertEqual(csv_rows[1][0:2], ["Maize Seed", "SEED-01"])
        self.assertEqual(workbook.sheetnames, ["Products", "Sales", "Stock Movements"])
        self.assertEqual(workbook["Products"]["A2"].value, "Maize Seed")

    def test_stock_update_validation_rejects_non_finite_quantities(self):
        product = Product.objects.create(
            name="Maize Seed",
            sku="SEED-01",
            category=self.category,
            unit=self.unit,
            purchase_price=Decimal("8.00"),
            stock_on_hand=Decimal("1.250"),
        )

        valid_rows, errors = validate_stock_update_rows([
            {
                "item_code": "seed-01",
                "quantity_added": "2.5",
                "unit_cost": "0",
                "batch_number": "",
                "expiry_date": "",
                "note": "",
            },
            {
                "item_code": "SEED-01",
                "quantity_added": "NaN",
                "unit_cost": "8",
                "batch_number": "",
                "expiry_date": "",
                "note": "",
            },
        ])

        self.assertEqual(len(valid_rows), 1)
        self.assertEqual(valid_rows[0]["product"].pk, product.pk)
        self.assertEqual(valid_rows[0]["current_stock"], Decimal("1.250"))
        self.assertEqual(valid_rows[0]["new_stock"], Decimal("3.750"))
        self.assertEqual(valid_rows[0]["unit_cost"], Decimal("8.00"))
        self.assertEqual(len(errors), 1)
        self.assertTrue(any("finite" in error for error in errors[0]["errors"]))

    def test_stock_update_import_uses_inventory_ledger_and_export_round_trips(self):
        product = Product.objects.create(
            name="Maize Seed",
            sku="SEED-01",
            category=self.category,
            unit=self.unit,
            purchase_price=Decimal("8.00"),
            stock_on_hand=Decimal("1.000"),
        )
        valid_rows, errors = validate_stock_update_rows([{
            "item_code": "SEED-01",
            "quantity_added": "2.500",
            "unit_cost": "",
            "batch_number": "",
            "expiry_date": "",
            "note": "Delivery",
        }])
        self.assertFalse(errors)

        applied = import_stock_update_rows(valid_rows, self.user)
        product.refresh_from_db()
        movement = StockMovement.objects.get(
            product=product,
            reference_type="CSVStockImport",
        )

        exported = list(csv.reader(StringIO(export_current_stock_csv())))
        self.assertEqual(applied, 1)
        self.assertEqual(product.stock_on_hand, Decimal("3.500"))
        self.assertEqual(movement.warehouse, self.warehouse)
        self.assertEqual(exported[0], ["item_code", "product_name", "current_stock", "unit"])
        self.assertEqual(exported[1], ["SEED-01", "Maize Seed", "3.500", "kg"])

    def test_uploaded_rows_support_csv_and_xlsx_dates(self):
        csv_upload = SimpleUploadedFile(
            "stock.csv",
            b"Item_Code,Quantity_Added\nSEED-01,2.5\n",
            content_type="text/csv",
        )
        self.assertEqual(
            read_uploaded_rows(csv_upload),
            [{"item_code": "SEED-01", "quantity_added": "2.5"}],
        )

        workbook = Workbook()
        worksheet = workbook.active
        worksheet.append(["item_code", "expiry_date"])
        worksheet.append(["SEED-01", date(2027, 1, 15)])
        buffer = BytesIO()
        workbook.save(buffer)
        xlsx_upload = SimpleUploadedFile(
            "stock.xlsx",
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertEqual(
            read_uploaded_rows(xlsx_upload),
            [{"item_code": "SEED-01", "expiry_date": "2027-01-15"}],
        )

    def test_import_export_pages_preview_and_confirm_products(self):
        self.client.force_login(self.user)
        home_response = self.client.get(reverse("webui:import_export_home"))
        self.assertEqual(home_response.status_code, 200)

        csv_content = (
            "name,item_code,category,unit,selling_price,purchase_price,"
            "opening_stock,reorder_level,description\n"
            "Maize Seed,SEED-02,Seeds,kg,12.00,8.00,2,1,Imported item\n"
        )
        upload = SimpleUploadedFile(
            "products.csv",
            csv_content.encode("utf-8"),
            content_type="text/csv",
        )
        preview_response = self.client.post(
            reverse("webui:import_products_preview"),
            {"file": upload},
        )

        self.assertEqual(preview_response.status_code, 200)
        self.assertContains(preview_response, "Maize Seed")
        self.assertEqual(preview_response.context["valid_count"], 1)

        confirm_response = self.client.post(
            reverse("webui:import_products_confirm")
        )

        self.assertRedirects(confirm_response, reverse("webui:simple_products"))
        product = Product.objects.get(sku="SEED-02")
        self.assertEqual(product.stock_on_hand, Decimal("2.000"))
        self.assertTrue(product.movements.filter(
            movement_type=StockMovement.TYPE_OPENING
        ).exists())
