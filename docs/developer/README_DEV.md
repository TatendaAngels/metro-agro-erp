# Metro Agro Hardware ERP Developer Guide

---

## 14. Shop Flow Additions (Builds 1–9)

### Key new URLs
- `/dashboard/today/` — Today summary with quick actions
- `/pos/` — POS with receipt modal
- `/manage/shop/products/` — product list and Add Stock actions
- `/manage/shop/add-stock/` — receive stock
- `/manage/shop/stock/` — Stock Management hub
- `/manage/shop/receive-goods/` — Receive Goods / GRN
- `/manage/shop/suppliers/` — Suppliers
- `/manage/shop/purchase-orders/` — Purchase Orders
- `/manage/shop/grns/` — Purchase Receipts / GRNs
- `/manage/shop/supplier-invoices/` — Supplier Invoices
- `/manage/shop/supplier-payments/add/` — Supplier Payments
- `/manage/shop/purchase-returns/` — Purchase Returns
- `/manage/shop/sale-returns/` — Customer Returns
- `/manage/shop/quotations/` — Quotations
- `/manage/shop/cash-shifts/` — Cash Shift summaries
- `/manage/shop/reports/` — Financial, sales, customer, supplier, and inventory reports
- `/manage/shop/import-export/` — CSV/Excel imports and exports
- `/manage/shop/backup/` — Backup Center
- `/manage/shop/users/` — Users &amp; Roles
- `/manage/shop/sync/` — Offline Sync status

### Accounting auto-posting
Sales, sale returns, GRNs, supplier payments, and expenses auto-post balanced journal entries through `apps/accounting/services.py` using the mappings in `BusinessSettings`. Missing mappings do not block business transactions; a warning is shown and the entry can be posted later.

### Print templates
Browser Print → Save as PDF is used for receipts and A4 documents. Templates include the POS receipt and purchase, supplier, payment, return, quotation, cash shift, and credit-note documents.

### Roles
- Admin/Owner/Manager: full access
- Cashier/Salesperson: POS, customers, products view, sales history, quotations, and cash shifts
- Storekeeper: products, stock, receiving, and purchasing
- Accountant: reports, accounting, expenses, and invoices

Permission checks use `apps/webui/permissions.py` with `role_in(...)`.
