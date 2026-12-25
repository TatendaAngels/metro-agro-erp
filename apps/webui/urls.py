from django.urls import path
from . import views

app_name = "webui"

urlpatterns = [
    path("business-settings/", views.business_settings_2026, name="business_settings"),
    path("transfer/<int:pk>/dispatch/", views.transfer_dispatch, name="transfer_dispatch"),
    path("transfer/<int:pk>/receive/", views.transfer_receive, name="transfer_receive"),
    path("stock-count/<int:pk>/approve/", views.stock_count_approve, name="stock_count_approve"),
    path("shop/products/", views.simple_products, name="simple_products"),
    path("shop/products/add/", views.simple_product_create, name="simple_product_add"),
    path("shop/products/<int:pk>/edit/", views.simple_product_edit, name="simple_product_edit"),
    path("shop/add-stock/", views.add_stock, name="add_stock"),
    path("shop/stock/", views.stock_hub, name="stock_hub"),
    path("shop/stock/remove/", views.remove_stock, name="remove_stock"),
    path("shop/units/", views.simple_units, name="simple_units"),
    path("shop/units/add/", views.simple_unit_create, name="simple_unit_add"),
    path("shop/units/<int:pk>/edit/", views.simple_unit_edit, name="simple_unit_edit"),
    path("shop/receipt-designer/", views.receipt_designer, name="receipt_designer"),
    path("shop/import-export/", views.import_export_home, name="import_export_home"),
    path("shop/import-export/template/<str:kind>/", views.download_template_csv, name="download_template"),
    path("shop/import-export/import-products/", views.import_products_preview, name="import_products_preview"),
    path("shop/import-export/confirm-products/", views.import_products_confirm, name="import_products_confirm"),
    path("shop/export/products.csv", views.export_products_csv_view, name="export_products_csv"),
    path("shop/export/customers.csv", views.export_customers_csv_view, name="export_customers_csv"),
    path("shop/export/stock.csv", views.export_stock_csv_view, name="export_stock_csv"),
    path("shop/export/sales.csv", views.export_sales_csv_view, name="export_sales_csv"),
    path("shop/export/excel/", views.export_excel_view, name="export_excel"),
    path("shop/customers/", views.simple_customers, name="simple_customers"),
    path("shop/customers/add/", views.simple_customer_create, name="simple_customer_add"),
    path("shop/customers/<int:pk>/edit/", views.simple_customer_edit, name="simple_customer_edit"),
    path("shop/expenses/", views.simple_expenses, name="simple_expenses"),
    path("shop/expenses/add/", views.simple_expense_create, name="simple_expense_add"),
    path("<str:slug>/", views.module_list, name="list"),
    path("<str:slug>/add/", views.module_create, name="create"),
    path("<str:slug>/<int:pk>/edit/", views.module_edit, name="edit"),
    path("grn/<int:pk>/receive/", views.grn_receive_action, name="grn_receive"),
]