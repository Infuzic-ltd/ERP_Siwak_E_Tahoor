# Siwak-e-Tahoor Solution ERP

ERP and supply-chain system for a miswak manufacturer and exporter, built with Django 6.1 (Python 3.12+).
It covers inventory with batch expiry, BOM-based production, export sales, purchasing, shipment tracking,
USD/PKR finance, WhatsApp/email notifications and reports, all in one app with role-based access.

## Quick start (Windows)

```powershell
cd D:\ERP_Siwak
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env                       # optional for development
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py seed_demo   # demo company + six months of history
.\.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000 and log in with one of the demo users:

| Username   | Password         | Role          |
|------------|------------------|---------------|
| `admin`    | `Admin@12345`    | Administrator |
| `sales`    | `Sales@12345`    | Sales         |
| `store`    | `Store@12345`    | Store         |
| `accounts` | `Accounts@12345` | Accounts      |

> **The database is not in git.** After cloning, the database is empty, so run `migrate` and then
> **either** `seed_demo` (sample data) **or** create a company as shown below.
> If you log in with a `createsuperuser` account that has no company, you are taken to a
> **Set up your company** page where you can create one or join an existing one.

For a real (non-demo) setup, skip `seed_demo` and run:

```powershell
.\.venv\Scripts\python manage.py create_company --name "Siwak-e-Tahoor" --admin-username owner --admin-password "<strong password>"
```

If the username already exists (for example one made with `createsuperuser`), `create_company` links that
user as the company's Administrator, and `--admin-password` is not needed.

Run the tests with `python manage.py test` (60 tests).

## Modules

| Module | What it does |
|---|---|
| **Dashboard** | Inventory value in PKR and USD, how many boxes can be produced, on-hold orders, open POs, receivables, BOM card, component availability, sales-order shortage analysis (PKR/USD toggle), 12-month sales chart, alerts. |
| **Sales** | Sales orders (manual or WhatsApp catalog), confirmation that locks the exchange rate of the order date, credit-limit hold, auto-planned production for shortfalls, partial dispatch, automatic invoice, proforma / packing list / commercial invoice prints with batch, mfg and expiry dates. |
| **Purchasing** | POs (rate locked when sent), goods receipt (GRN) with batch capture, supplier bills, lead-time alerts for late POs, reorder suggestions, one-click draft POs from a sales order's shortage. |
| **Inventory** | Raw, packaging and finished goods; warehouse-wise stock; weighted-average cost; batches with expiry; FEFO picking; expired and blocked batches can never ship; adjustments and transfers; immutable stock ledger. |
| **Production** | Bill of materials, production capacity ("boxes can be produced"), production orders that consume components and create a finished batch (expiry = mfg + 6 months), printable box labels. |
| **Supply chain** | Import/export shipments with container, B/L, vessel, ETD/ETA and customs status; tracking timeline; public tracking link for customers; automatic WhatsApp/email updates. |
| **Finance** | Cash/bank accounts, customer receipts and supplier payments, realised FX gain/loss, expenses, customer and supplier ledgers with running balance, opening balances. |
| **Reports** | P&L, profit by product and by customer (PKR and USD), sales and purchase registers, receivables and payables aging, cash flow, stock valuation, low stock, dead stock, batch expiry, late POs. Every report exports to CSV/Excel. |
| **Settings** | Company profile and invoice terms, users and roles, exchange rates (manual or daily auto-fetch), WhatsApp/email log. |

### Roles

Administrator (everything) · Manager (everything except users and settings) · Sales · Purchase ·
Store (inventory, production, receiving, dispatch) · Accounts (finance and financial reports).
After adding new models or permissions, run `python manage.py setup_roles`.

## Daily automation

Schedule these commands with Windows Task Scheduler or cron:

| Command | When | Does |
|---|---|---|
| `manage.py run_daily_jobs` | once a day (e.g. 21:00) | Fetches USD/EUR/GBP/AED/SAR → PKR rates, auto-blocks expired batches, alerts the team about overdue invoices, sends the owner's daily sales and profit report on WhatsApp/email |
| `manage.py send_notifications` | every 5 minutes | Retries queued or failed WhatsApp/email messages |

## WhatsApp

Without credentials, every message is still logged (Settings → WhatsApp / Email Log) with a click-to-chat
button, so staff can send it from their phone. To send automatically through the **WhatsApp Cloud API**:

1. Create a Meta app with WhatsApp, then set `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`,
   `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN` in `.env`.
2. Set the webhook URL to `https://<your-domain>/integrations/whatsapp/webhook/`.
3. In Django admin (`/admin/`, superuser only) set the company's *WhatsApp phone number ID*. Catalog
   orders then arrive as draft sales orders; WhatsApp catalog product IDs must equal the item SKUs.

Meta only delivers free-form text inside the 24-hour customer-service window. For messages outside it
(e.g. shipment updates days later), create approved message templates in Meta and adapt
`notifications/services.py::_send_whatsapp`.

## Production deployment checklist

- `DJANGO_DEBUG=False`, a long random `DJANGO_SECRET_KEY`, and correct `DJANGO_ALLOWED_HOSTS`,
  `DJANGO_CSRF_TRUSTED_ORIGINS` and `SITE_URL` (used in tracking links).
- **Use PostgreSQL**: set `DATABASE_URL` to the Neon connection string (pooled `-pooler` host, keep
  `?sslmode=require`), then `python manage.py migrate`. Row locking (`SELECT … FOR UPDATE`) prevents
  overselling and duplicate document numbers under concurrent use; SQLite serialises writes instead.
- `python manage.py collectstatic`, then serve with gunicorn (Linux) or waitress (Windows) behind HTTPS.
- Configure SMTP (`EMAIL_*`) and schedule the two commands above.
- Create a Django superuser (`createsuperuser`) only for the platform operator. `/admin/` sees all companies.

## Design notes for developers

- **Multi-company isolation**: every business table has a `company` FK (`core.models.CompanyScopedModel`).
  `CurrentCompanyMiddleware` sets `request.company`; all views go through `core.mixins` (company-filtered
  querysets, `get_object_or_404(..., company=...)`) and all forms through `core.forms.scope_choice_fields`,
  so dropdowns and posted IDs can only reference the user's own company.
- **Business logic lives in `services.py`** in each app (views stay thin). Every stock change goes through
  `inventory.services.post_movement`, which locks the item and balance rows inside a transaction.
- **Currency**: PKR is the books currency. Documents store their currency plus the rate locked at
  confirmation/sending, and PKR amounts are stored alongside, so reports never re-convert history.
- **Document numbers** (`SO-2026-0001`, …) come from `core.numbering.next_number` and are gap-free per company and year.
- **Posted documents are immutable**: confirmed orders, GRNs, invoices and payments cannot be edited.
  Corrections use cancellations, stock adjustments or ledger adjustments.

## Known limitations

- Finance is a sub-ledger system (customer/supplier ledgers, cash, expenses, P&L), not a full double-entry
  general ledger with a chart of accounts and balance sheet.
- Sales returns, credit notes and payment reversals are not built yet.
- Printing uses the browser's "Save as PDF"; there is no server-side PDF generation.
