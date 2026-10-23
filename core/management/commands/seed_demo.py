"""Demo data that mirrors the Miswak ERP mockup, with six months of realistic history."""
import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import Company, ExchangeRate, RateSource, UserProfile
from core.roles import sync_roles
from finance.models import CashAccount, ExpenseCategory, PaymentDirection, PaymentMethod
from finance.services import record_expense, record_payment
from inventory.models import Item, ItemCategory, MovementType, Unit, Warehouse
from inventory.services import adjust_stock
from logistics.models import Shipment, ShipmentMode, ShipmentStatus
from logistics.services import update_status
from partners.models import Customer, Supplier
from production.models import BillOfMaterials, BOMLine
from production.services import complete_production, create_production_order
from purchasing.models import PurchaseOrder, PurchaseOrderLine
from purchasing.services import receive_goods, recalculate_total as recalc_po, send_order
from sales.models import SalesOrder, SalesOrderLine
from sales.services import confirm_order, dispatch_order, recalculate_total as recalc_so

COMPANY_NAME = "Siwak-e-Tahoor"
DEMO_USERS = [
    ("admin", "Admin@12345", "Administrator", "Abdullah", "Mahmood"),
    ("sales", "Sales@12345", "Sales", "Sales", "Officer"),
    ("store", "Store@12345", "Store", "Store", "Keeper"),
    ("accounts", "Accounts@12345", "Accounts", "Accounts", "Officer"),
]
# PKR per unit, today; history drifts slightly so locked rates differ from today's.
TODAY_RATES = {"USD": "278.45", "EUR": "301.20", "GBP": "352.60", "AED": "75.82", "SAR": "74.25"}


class Command(BaseCommand):
    help = "Create the Siwak-e-Tahoor demo company with users, items, BOM, stock, orders and finance history."

    @transaction.atomic
    def handle(self, *args, **options):
        if Company.objects.filter(name=COMPANY_NAME).exists():
            raise CommandError(f"'{COMPANY_NAME}' already exists. Delete db.sqlite3 and migrate again to re-seed.")
        User = get_user_model()
        if User.objects.filter(username__in=[u[0] for u in DEMO_USERS]).exists():
            raise CommandError("Demo usernames already exist.")

        sync_roles()
        self.today = timezone.localdate()
        self.company = self._company()
        self.user = self._users()
        self._rates()
        self.main, self.fg_store = self._warehouses()
        self._partners()
        self._items()
        self._bom()
        self._accounts()
        self._history()
        self._current_orders()
        self.stdout.write(self.style.SUCCESS("Demo data created. Log in with:"))
        for username, password, role, *_ in DEMO_USERS:
            self.stdout.write(f"  {username:<9} / {password:<15} ({role})")

    def days_ago(self, days):
        return self.today - datetime.timedelta(days=days)

    def _company(self):
        return Company.objects.create(
            name=COMPANY_NAME,
            legal_name="Siwak-e-Tahoor (Pvt.) Ltd.",
            tagline="Natural Miswak — Export Quality",
            ntn="1234567-8",
            address="Plot 14, Sector 7-A, Korangi Industrial Area",
            city="Karachi",
            phone="+92 21 3500 0000",
            email="info@siwaketahoor.com",
            owner_whatsapp="923001234567",
            notify_whatsapp_numbers="923001234567",
            bank_details="Meezan Bank Ltd, Korangi Branch\nIBAN: PK00MEZN0000000000000000\nSWIFT: MEZNPKKA",
            invoice_terms="Goods once sold are not returnable. Payment by TT within agreed terms.",
        )

    def _users(self):
        User = get_user_model()
        first = None
        for username, password, role, first_name, last_name in DEMO_USERS:
            user = User.objects.create_user(username=username, password=password, first_name=first_name, last_name=last_name)
            UserProfile.objects.create(user=user, company=self.company)
            user.groups.add(Group.objects.get(name=role))
            first = first or user
        return first

    def _rates(self):
        rows = []
        for week in range(30, -1, -1):
            date = self.days_ago(week * 7)
            for currency, today_rate in TODAY_RATES.items():
                # The rupee drifts ~0.06% weaker per week, so older locked rates differ from today's.
                drift = Decimal("1") + Decimal(week) * Decimal("0.0006")
                rows.append(ExchangeRate(company=self.company, date=date, currency=currency,
                                         rate=(Decimal(today_rate) / drift).quantize(Decimal("0.0001")),
                                         source=RateSource.API))
        ExchangeRate.objects.bulk_create(rows)

    def _warehouses(self):
        main = Warehouse.objects.create(company=self.company, code="KHI-MAIN", name="Main Warehouse Karachi",
                                        address="Korangi Industrial Area", is_default=True)
        fg = Warehouse.objects.create(company=self.company, code="KHI-FG", name="Export Dispatch Store",
                                      address="Port Qasim")
        return main, fg

    def _partners(self):
        c = self.company
        self.peelu = Supplier.objects.create(company=c, name="Peelu Farms Lasbela", contact_person="Ghulam Rasool",
                                             phone="+92 300 1112233", whatsapp="923001112233", city="Lasbela",
                                             lead_time_days=7, payment_terms_days=15)
        self.packaging = Supplier.objects.create(company=c, name="Karachi Packaging Co.", contact_person="Imran Ali",
                                                 phone="+92 321 4445566", whatsapp="923214445566", city="Karachi",
                                                 lead_time_days=5, payment_terms_days=30)
        self.printer = Supplier.objects.create(company=c, name="PrintPro Lahore", contact_person="Hassan Raza",
                                               phone="+92 333 7778899", city="Lahore", lead_time_days=4)
        self.al_noor = Customer.objects.create(company=c, name="Al Noor Traders", contact_person="Abdul Rahman",
                                               phone="+966 50 123 4567", whatsapp="966501234567", city="Jeddah",
                                               country="Saudi Arabia", currency="USD", payment_terms_days=45)
        self.madina = Customer.objects.create(company=c, name="Madina Naturals Ltd", contact_person="Yusuf Patel",
                                              phone="+44 7700 900123", whatsapp="447700900123", city="Birmingham",
                                              country="United Kingdom", currency="USD", payment_terms_days=30)
        self.hamza = Customer.objects.create(company=c, name="Hamza General Store", contact_person="Hamza Khan",
                                             phone="+92 345 1234567", whatsapp="923451234567", city="Karachi",
                                             payment_terms_days=15)

    def _items(self):
        c = self.company
        self.stick = Item.objects.create(company=c, sku="RM-STICK", name="Miswak Stick", category=ItemCategory.RAW,
                                         unit=Unit.STICK, standard_cost=500, reorder_level=15000, reorder_qty=10000,
                                         track_batches=True, shelf_life_months=12, preferred_supplier=self.peelu,
                                         net_weight_kg=Decimal("0.015"))
        self.wrapper = Item.objects.create(company=c, sku="PK-WRAP", name="Wrapper", category=ItemCategory.PACKAGING,
                                           unit=Unit.PCS, standard_cost=150, reorder_level=8000, reorder_qty=10000,
                                           preferred_supplier=self.packaging)
        self.box = Item.objects.create(company=c, sku="PK-BOX", name="Packaging Box", category=ItemCategory.PACKAGING,
                                       unit=Unit.PCS, standard_cost=1000, reorder_level=2500, reorder_qty=2000,
                                       preferred_supplier=self.packaging)
        self.card = Item.objects.create(company=c, sku="PK-CARD", name="Thank You Card", category=ItemCategory.PACKAGING,
                                        unit=Unit.PCS, standard_cost=100, reorder_level=1000, reorder_qty=3000,
                                        preferred_supplier=self.printer)
        self.miswak_box = Item.objects.create(company=c, sku="FG-MSWK-5", name="Miswak Box (5 sticks)",
                                              category=ItemCategory.FINISHED, unit=Unit.BOX, hs_code="9603.21.00",
                                              standard_cost=4350, sale_price_pkr=6500, sale_price_usd=24,
                                              track_batches=True, net_weight_kg=Decimal("0.110"))

    def _bom(self):
        self.bom = BillOfMaterials.objects.create(company=self.company, product=self.miswak_box,
                                                  name="Miswak Box — standard pack")
        for component, quantity in ((self.stick, 5), (self.wrapper, 5), (self.box, 1), (self.card, 1)):
            BOMLine.objects.create(bom=self.bom, component=component, quantity=quantity)

    def _accounts(self):
        c = self.company
        self.cash = CashAccount.objects.create(company=c, name="Cash in Hand", account_type="CASH", opening_balance=250000)
        self.bank = CashAccount.objects.create(company=c, name="Meezan Bank PKR", bank_name="Meezan Bank",
                                               account_number="0101-0123456", opening_balance=4500000)
        self.usd_bank = CashAccount.objects.create(company=c, name="Meezan Bank USD", currency="USD",
                                                   bank_name="Meezan Bank", account_number="0101-0654321",
                                                   opening_balance=5000)

    def _history(self):
        c, u = self.company, self.user
        opening = self.days_ago(180)
        # Opening stock sized so that after six months of activity the stock equals the mockup.
        for item, qty in ((self.stick, 15450), (self.wrapper, 14800), (self.box, 2750), (self.card, 2400)):
            adjust_stock(company=c, item=item, warehouse=self.main, quantity=qty, movement_type=MovementType.OPENING,
                         unit_cost=item.standard_cost, mfg_date=opening, note="Opening stock", user=u, date=opening)

        po = PurchaseOrder.objects.create(company=c, supplier=self.printer, order_date=self.days_ago(105),
                                          warehouse=self.main, created_by=u)
        PurchaseOrderLine.objects.create(order=po, item=self.card, quantity=1000, unit_price=100)
        recalc_po(po)
        send_order(po, u)
        line = po.lines.get()
        receipt = receive_goods(po, warehouse=self.main, user=u, date=self.days_ago(100), supplier_invoice_no="PP-7781",
                                lines=[{"line_id": line.pk, "quantity": 1000}])
        record_payment(company=c, user=u, direction=PaymentDirection.OUT, date=self.days_ago(90), party=self.printer,
                       account=self.bank, amount=receipt.total, currency="PKR", method=PaymentMethod.BANK,
                       goods_receipt=receipt, reference="IBFT-55120")

        production = create_production_order(company=c, product=self.miswak_box, quantity=600, warehouse=self.main, user=u)
        production.planned_date = self.days_ago(150)
        production.save(update_fields=["planned_date"])
        complete_production(production, u, date=self.days_ago(150))

        for index, days in enumerate((140, 110, 80, 50, 20)):
            order = self._order(self.hamza, "PKR", 80, 6500, self.days_ago(days))
            confirm_order(order, u)
            delivery = dispatch_order(order, warehouse=self.main, quantities={order.lines.get().pk: 80}, user=u,
                                      date=self.days_ago(days), packages=4)
            if index < 4:
                record_payment(company=c, user=u, direction=PaymentDirection.IN, date=self.days_ago(days - 10),
                               party=self.hamza, account=self.cash, amount=delivery.invoice.total, currency="PKR",
                               method=PaymentMethod.CASH, invoice=delivery.invoice)

        export = self._order(self.madina, "USD", 100, 24, self.days_ago(60), destination="United Kingdom",
                             incoterm="FOB", ports=("Karachi", "Felixstowe"))
        confirm_order(export, u)
        delivery = dispatch_order(export, warehouse=self.main, quantities={export.lines.get().pk: 100}, user=u,
                                  date=self.days_ago(55), packages=5, gross_weight_kg=Decimal("14"),
                                  vehicle_or_container="MSCU 482193-0")
        record_payment(company=c, user=u, direction=PaymentDirection.IN, date=self.days_ago(25), party=self.madina,
                       account=self.usd_bank, amount=1500, currency="USD", method=PaymentMethod.BANK,
                       invoice=delivery.invoice, reference="TT-UK-2210")
        shipment = Shipment.objects.create(company=c, sales_order=export, delivery=delivery, mode=ShipmentMode.SEA,
                                           carrier="MSC", container_number="MSCU 482193-0", bl_number="MEDUKH221045",
                                           vessel_or_flight="MSC AURORA", port_of_loading="Karachi",
                                           port_of_discharge="Felixstowe", etd=self.days_ago(52), eta=self.days_ago(20),
                                           created_by=u)
        for status, location in ((ShipmentStatus.SHIPPED, "Karachi Port"), (ShipmentStatus.IN_TRANSIT, "Jebel Ali"),
                                 (ShipmentStatus.AT_PORT, "Felixstowe")):
            update_status(shipment, status=status, user=u, location=location)

        for days, category, description, amount in (
            (150, ExpenseCategory.RENT, "Warehouse rent", 180000),
            (120, ExpenseCategory.RENT, "Warehouse rent", 180000),
            (90, ExpenseCategory.RENT, "Warehouse rent", 180000),
            (60, ExpenseCategory.RENT, "Warehouse rent", 180000),
            (30, ExpenseCategory.RENT, "Warehouse rent", 180000),
            (28, ExpenseCategory.SALARIES, "Staff salaries", 420000),
            (54, ExpenseCategory.FREIGHT, "Inland haulage to Karachi Port", 35000),
            (53, ExpenseCategory.CUSTOMS, "Export GD filing & clearing", 22000),
        ):
            record_expense(company=c, user=u, date=self.days_ago(days), category=category, description=description,
                           account=self.bank, amount=amount, currency="PKR")

    def _current_orders(self):
        c, u = self.company, self.user
        late_po = PurchaseOrder.objects.create(company=c, supplier=self.peelu, order_date=self.days_ago(12),
                                               warehouse=self.main, created_by=u, notes="Monthly stick supply")
        PurchaseOrderLine.objects.create(order=late_po, item=self.stick, quantity=5000, unit_price=480)
        recalc_po(late_po)
        send_order(late_po, u)

        self._order(self.madina, "USD", 1200, 23.5, self.today, destination="United Kingdom", incoterm="FOB",
                    ports=("Karachi", "Felixstowe"))
        # Created last so the dashboard opens on it, like the mockup's 3,000-box order.
        order = self._order(self.al_noor, "USD", 3000, 24, self.today, destination="Saudi Arabia", incoterm="CIF",
                            ports=("Karachi", "Jeddah"), reference="ANT-PO-0067")
        confirm_order(order, u)

    def _order(self, customer, currency, quantity, price, date, destination="", incoterm="", ports=("", ""),
               reference=""):
        order = SalesOrder.objects.create(
            company=self.company, created_by=self.user, customer=customer, order_date=date, currency=currency,
            warehouse=self.main, destination_country=destination, incoterm=incoterm, port_of_loading=ports[0],
            port_of_discharge=ports[1], customer_reference=reference,
        )
        SalesOrderLine.objects.create(order=order, item=self.miswak_box, quantity=quantity, unit_price=price)
        recalc_so(order)
        return order
