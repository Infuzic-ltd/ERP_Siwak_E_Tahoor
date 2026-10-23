"""Test fixtures shared by every app's tests (mirrors the Miswak box mockup)."""
import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from core.models import Company, ExchangeRate, UserProfile
from core.roles import sync_roles
from finance.models import CashAccount
from inventory.models import Item, ItemCategory, MovementType, Unit, Warehouse
from inventory.services import adjust_stock
from partners.models import Customer, Supplier
from production.models import BillOfMaterials, BOMLine


class ErpWorld:
    """A complete small company: users, warehouse, items, BOM, rates, partners."""

    def __init__(self, name="Siwak Test", username="admin", role="Administrator"):
        sync_roles()
        self.today = timezone.localdate()
        self.company = Company.objects.create(name=name)
        self.user = get_user_model().objects.create_user(username=username, password="pass-12345")
        UserProfile.objects.create(user=self.user, company=self.company)
        self.user.groups.add(Group.objects.get(name=role))
        self.warehouse = Warehouse.objects.create(company=self.company, code="MAIN", name="Main", is_default=True)
        self.supplier = Supplier.objects.create(company=self.company, name="Peelu Farms", lead_time_days=7)
        self.customer = Customer.objects.create(company=self.company, name="Al Noor Traders", currency="USD",
                                                payment_terms_days=30)
        self.local_customer = Customer.objects.create(company=self.company, name="Hamza Store")
        self.stick = self.item("RM-STICK", "Miswak Stick", ItemCategory.RAW, 500, Unit.STICK, track_batches=True)
        self.wrapper = self.item("PK-WRAP", "Wrapper", ItemCategory.PACKAGING, 150)
        self.box = self.item("PK-BOX", "Packaging Box", ItemCategory.PACKAGING, 1000)
        self.card = self.item("PK-CARD", "Thank You Card", ItemCategory.PACKAGING, 100)
        self.product = self.item("FG-BOX", "Miswak Box", ItemCategory.FINISHED, 0, Unit.BOX, track_batches=True,
                                 sale_price_usd=24)
        self.bom = BillOfMaterials.objects.create(company=self.company, product=self.product, name="Std box")
        for component, quantity in ((self.stick, 5), (self.wrapper, 5), (self.box, 1), (self.card, 1)):
            BOMLine.objects.create(bom=self.bom, component=component, quantity=quantity)
        ExchangeRate.objects.create(company=self.company, date=self.today - datetime.timedelta(days=30),
                                    currency="USD", rate=Decimal("275.0000"))
        ExchangeRate.objects.create(company=self.company, date=self.today, currency="USD", rate=Decimal("278.4500"))
        self.bank = CashAccount.objects.create(company=self.company, name="Bank PKR")
        self.usd_bank = CashAccount.objects.create(company=self.company, name="Bank USD", currency="USD")

    def item(self, sku, name, category, cost, unit=Unit.PCS, **extra):
        return Item.objects.create(company=self.company, sku=sku, name=name, category=category, unit=unit,
                                   standard_cost=cost, preferred_supplier=self.supplier, **extra)

    def stock(self, item, quantity, cost=None, mfg_date=None, expiry_date=None, batch_no=""):
        adjust_stock(company=self.company, item=item, warehouse=self.warehouse, quantity=Decimal(quantity),
                     movement_type=MovementType.OPENING, user=self.user,
                     unit_cost=item.standard_cost if cost is None else cost,
                     mfg_date=mfg_date, expiry_date=expiry_date, batch_no=batch_no, note="test")

    def mockup_stock(self):
        """Stock levels from the dashboard mockup."""
        self.stock(self.stick, 12450)
        self.stock(self.wrapper, 11800)
        self.stock(self.box, 2150)
        self.stock(self.card, 2800)
