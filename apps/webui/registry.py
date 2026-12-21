"""
Registry for the 2026 ERP Management UI.
Every module uses this clean metadata to render tables, filters, forms,
and safe actions. No hardcoded business data.
"""
from dataclasses import dataclass, field
from typing import Callable

from apps.accounting.models import Account, Expense, JournalEntry
from apps.core.models import Branch, BusinessSettings, Category, UnitOfMeasure, Warehouse
from apps.customers.models import Customer, CustomerPayment
from apps.inventory.models import Product, StockAdjustment, StockBatch, StockMovement
from apps.purchasing.models import (
    GoodsReceivedNote, PurchaseOrder, PurchaseReturn, Supplier, SupplierInvoice, SupplierPayment,
)
from apps.sales.models import CashReconciliation, Sale, SaleReturn
from apps.accounts.models import User
from apps.inventory.models import (
    Product, StockAdjustment, StockBatch, StockCount, StockMovement, StockTransfer,
)


@dataclass
class UIModelConfig:
    model: object
    slug: str
    title: str
    singular: str
    icon: str = "box"
    list_fields: list[str] = field(default_factory=list)
    search_fields: list[str] = field(default_factory=list)
    form_fields: list[str] = field(default_factory=list)
    readonly_fields: list[str] = field(default_factory=list)
    post_save_hook: Callable | None = None


REGISTRY: list[UIModelConfig] = [
    UIModelConfig(
        model=Product, slug="products", title="Products & Stock", singular="Product",
        icon="box",
        list_fields=["sku", "name", "category", "unit", "selling_price", "stock_on_hand", "status"],
        search_fields=["name", "sku", "barcode", "brand"],
        form_fields=[
            "name", "sku", "barcode", "category", "brand", "unit",
            "purchase_price", "selling_price", "wholesale_price", "min_selling_price",
            "reorder_level", "tax_rate", "track_batch", "track_expiry", "status", "description",
        ],
        readonly_fields=["stock_on_hand"],
    ),
    UIModelConfig(
        model=StockBatch, slug="stock-batches", title="Stock Batches", singular="Stock Batch",
        icon="layers",
        list_fields=["product", "batch_number", "branch", "expiry_date", "quantity_remaining", "unit_cost"],
        search_fields=["product__name", "batch_number", "lot_number"],
        form_fields=["product", "branch", "warehouse", "batch_number", "lot_number", "expiry_date", "unit_cost"],
        readonly_fields=["quantity_remaining"],
    ),
    UIModelConfig(
        model=StockMovement, slug="stock-movements", title="Stock Ledger", singular="Stock Movement",
        icon="activity",
        list_fields=["created_at", "product", "branch", "movement_type", "quantity", "unit_cost", "reason"],
        search_fields=["product__name", "reference_id", "reason"],
        form_fields=[],
        readonly_fields=["product", "branch", "warehouse", "movement_type", "quantity", "reason"],
    ),
        UIModelConfig(
        model=StockTransfer, slug="stock-transfers", title="Stock Transfers", singular="Transfer",
        icon="repeat",
        list_fields=["reference", "from_branch", "to_branch", "status", "created_at"],
        search_fields=["reference"],
        form_fields=["reference", "from_branch", "from_warehouse", "to_branch", "to_warehouse", "notes"],
    ),
    UIModelConfig(
        model=StockCount, slug="stock-counts", title="Stock Counts", singular="Stock Count",
        icon="check-square",
        list_fields=["id", "branch", "warehouse", "count_date", "status", "created_at"],
        search_fields=["notes"],
        form_fields=["branch", "warehouse", "count_date", "notes"],
    ),
    UIModelConfig(
        model=Supplier, slug="suppliers", title="Suppliers", singular="Supplier",
        icon="truck",
        list_fields=["name", "contact_person", "phone", "email", "is_active"],
        search_fields=["name", "phone", "email"],
        form_fields=["name", "contact_person", "phone", "email", "address", "tax_number", "payment_terms_days", "is_active"],
    ),
    UIModelConfig(
        model=PurchaseOrder, slug="purchase-orders", title="Purchase Orders", singular="Purchase Order",
        icon="file-text",
        list_fields=["po_number", "supplier", "branch", "status", "expected_date", "created_at"],
        search_fields=["po_number", "supplier__name"],
        form_fields=["po_number", "supplier", "branch", "expected_date", "status", "notes"],
    ),
    UIModelConfig(
        model=GoodsReceivedNote, slug="goods-received", title="Goods Received Notes", singular="GRN",
        icon="package",
        list_fields=["grn_number", "supplier", "branch", "received_date", "stock_applied"],
        search_fields=["grn_number", "supplier__name"],
        form_fields=["grn_number", "supplier", "purchase_order", "branch", "warehouse", "received_date", "notes"],
        readonly_fields=["stock_applied"],
    ),
    UIModelConfig(
        model=Customer, slug="customers", title="Customers", singular="Customer",
        icon="users",
        list_fields=["name", "customer_type", "phone", "credit_limit", "branch", "is_active"],
        search_fields=["name", "phone", "email"],
        form_fields=["name", "customer_type", "phone", "email", "address", "credit_limit", "payment_terms_days", "branch", "is_active"],
    ),
    UIModelConfig(
        model=Sale, slug="sales", title="Sales History", singular="Sale",
        icon="shopping-cart",
        list_fields=["sale_number", "branch", "cashier", "customer", "status", "total", "currency", "created_at"],
        search_fields=["sale_number", "customer__name"],
        form_fields=[],
    ),
    UIModelConfig(
        model=Account, slug="accounts", title="Chart of Accounts", singular="Account",
        icon="book",
        list_fields=["code", "name", "account_type", "is_active"],
        search_fields=["code", "name"],
        form_fields=["code", "name", "account_type", "parent", "description", "is_active"],
    ),
    UIModelConfig(
        model=JournalEntry, slug="journal-entries", title="Journal Ledger", singular="Journal Entry",
        icon="dollar-sign",
        list_fields=["entry_number", "date", "description", "reference_type", "status"],
        search_fields=["entry_number", "description", "reference_id"],
        form_fields=[],
    ),
    UIModelConfig(
        model=Expense, slug="expenses", title="Expenses", singular="Expense",
        icon="credit-card",
        list_fields=["date", "description", "amount", "branch", "account"],
        search_fields=["description", "reference"],
        form_fields=["branch", "description", "amount", "account", "paid_from", "date", "reference"],
    ),
    UIModelConfig(
        model=Branch, slug="branches", title="Branches", singular="Branch",
        icon="map-pin",
        list_fields=["name", "code", "currency", "is_active"],
        search_fields=["name", "code"],
        form_fields=["name", "code", "address", "phone", "email", "currency", "is_active"],
    ),
    UIModelConfig(
        model=Warehouse, slug="warehouses", title="Warehouses", singular="Warehouse",
        icon="home",
        list_fields=["name", "code", "branch", "is_active"],
        search_fields=["name", "code"],
        form_fields=["branch", "name", "code", "is_active"],
    ),
    UIModelConfig(
        model=Category, slug="categories", title="Categories", singular="Category",
        icon="tag",
        list_fields=["name", "parent", "is_active"],
        search_fields=["name"],
        form_fields=["name", "parent", "description", "is_active"],
    ),
    UIModelConfig(
        model=UnitOfMeasure, slug="units", title="Units of Measure", singular="Unit",
        icon="sliders",
        list_fields=["name", "code", "conversion_factor", "is_active"],
        search_fields=["name", "code"],
        form_fields=["name", "code", "base_unit", "conversion_factor", "is_active"],
    ),
]

MODEL_MAP = {cfg.slug: cfg for cfg in REGISTRY}