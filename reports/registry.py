"""The report catalogue. To add a report: write its build function in the matching
module under ``reports/definitions/`` and add one ``Report(...)`` line below.
"""
from .base import FINANCIAL, OPERATIONAL, Report
from .definitions import finance, inventory, logistics, purchasing, sales

REPORTS = [
    # Sales
    Report("sales-invoices", "Sales Invoice Report", "Sales", FINANCIAL, sales.sales_invoice_report,
           description="Every invoice with paid and outstanding amounts."),
    Report("sales-orders", "Sales Order Report", "Sales", OPERATIONAL, sales.sales_order_report,
           description="Orders with dispatched quantity and status."),
    Report("customer-balances", "Customer Balances", "Sales", FINANCIAL, sales.customer_balances,
           description="What each customer owes as of the 'To' date."),
    Report("sales-register", "Sales Register (with profit)", "Sales", FINANCIAL, sales.sales_register),
    Report("monthly-sales", "Monthly Sales", "Sales", FINANCIAL, sales.monthly_sales),
    Report("dispatches", "Dispatch & Batch Traceability", "Sales", OPERATIONAL, sales.dispatch_report,
           description="What was shipped to whom, with batch and expiry."),
    # Purchasing
    Report("purchase-orders", "Purchase Order Report", "Purchasing", OPERATIONAL, purchasing.purchase_order_report,
           description="POs with received quantity, status and late flags."),
    Report("pending-deliveries", "Pending Supplier Deliveries", "Purchasing", OPERATIONAL,
           purchasing.pending_deliveries, uses_dates=False),
    Report("supplier-balances", "Supplier Balances", "Purchasing", FINANCIAL, purchasing.supplier_balances,
           description="What you owe each supplier as of the 'To' date."),
    Report("purchases-by-supplier", "Purchases by Supplier", "Purchasing", FINANCIAL, purchasing.purchases_by_supplier),
    Report("purchase-register", "Purchase Register (GRN)", "Purchasing", OPERATIONAL, purchasing.purchase_register),
    Report("overdue-pos", "Late Purchase Orders (Lead-time Alerts)", "Purchasing", OPERATIONAL,
           purchasing.overdue_purchase_orders, uses_dates=False),
    # Inventory & production
    Report("stock-movement", "Stock Movement Summary", "Inventory", OPERATIONAL, inventory.stock_movement_summary,
           description="Opening, in, out and closing per item."),
    Report("stock-valuation", "Stock Valuation", "Inventory", FINANCIAL, inventory.stock_valuation, uses_dates=False),
    Report("production", "Production Report", "Inventory", OPERATIONAL, inventory.production_report),
    Report("low-stock", "Low Stock Alert", "Inventory", OPERATIONAL, inventory.low_stock, uses_dates=False),
    Report("dead-stock", "Dead Stock", "Inventory", OPERATIONAL, inventory.dead_stock, uses_dates=False),
    Report("expiry", "Batch Expiry", "Inventory", OPERATIONAL, inventory.expiry_report, uses_dates=False),
    # Finance
    Report("profit-loss", "Profit & Loss", "Finance", FINANCIAL, finance.profit_and_loss,
           description="Revenue, COGS, expenses and FX gain/loss in PKR."),
    Report("profit-by-product", "Profit by Product", "Finance", FINANCIAL, sales.profit_by_product),
    Report("profit-by-customer", "Profit by Customer", "Finance", FINANCIAL, sales.profit_by_customer),
    Report("receivables-aging", "Receivables Aging", "Finance", FINANCIAL, finance.receivables_aging,
           description="Uses the 'To' date as the as-of date."),
    Report("payables-aging", "Payables Aging", "Finance", FINANCIAL, finance.payables_aging,
           description="Uses the 'To' date as the as-of date."),
    Report("receipts-payments", "Receipts & Payments", "Finance", FINANCIAL, finance.receipts_and_payments),
    Report("expenses", "Expenses by Category", "Finance", FINANCIAL, finance.expenses_by_category),
    Report("cash-flow", "Cash Flow (Inflow / Outflow)", "Finance", FINANCIAL, finance.cash_flow),
    Report("cash-bank", "Cash & Bank Balances", "Finance", FINANCIAL, finance.cash_bank_balances, uses_dates=False),
    # Supply chain
    Report("shipments", "Shipment Report", "Supply Chain", OPERATIONAL, logistics.shipment_report,
           description="Shipments created in the period with container, B/L and customs status."),
]
REPORTS_BY_SLUG = {report.slug: report for report in REPORTS}
