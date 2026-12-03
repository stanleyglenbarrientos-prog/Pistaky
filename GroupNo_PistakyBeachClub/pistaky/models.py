"""Domain models for the Pistaky Beach Club system.

OOP concepts shown in this module
---------------------------------
* Abstraction   - ``Record`` and ``Staff`` are abstract base classes (abc.ABC).
                  ``Server`` and ``Cashier`` override the abstract members.
* Encapsulation - every attribute is private (``__name``) and is reached only
                  through ``@property`` getters/setters that validate input.
"""

import hashlib
import hmac
import re
import secrets
from abc import ABC, abstractmethod
from datetime import datetime

from .exceptions import OutOfStockError, ValidationError

DATE_FMT = "%Y-%m-%d"
TIME_FMT = "%H:%M"
STAMP_FMT = "%Y-%m-%d %H:%M:%S"


# --------------------------------------------------------------------------
# Validation helpers (raise ValidationError, never return bad data)
# --------------------------------------------------------------------------
def clean_text(value, field, min_len=1, max_len=80):
    """Return a stripped string or raise ValidationError."""
    text = str(value if value is not None else "").strip()
    if not min_len <= len(text) <= max_len:
        raise ValidationError(
            f"{field} must be {min_len}-{max_len} characters long."
        )
    return text


def clean_number(value, field, minimum=0.0, maximum=1_000_000.0):
    """Return a float rounded to 2 decimals or raise ValidationError."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a number.") from None
    if not minimum <= number <= maximum:
        raise ValidationError(f"{field} must be between {minimum:g} and {maximum:g}.")
    return round(number, 2)


def clean_int(value, field, minimum=0, maximum=100_000):
    """Return an int or raise ValidationError."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a whole number.") from None
    if not minimum <= number <= maximum:
        raise ValidationError(f"{field} must be between {minimum} and {maximum}.")
    return number


def clean_bool(value):
    """Turn form/JSON values ('on', 'true', 1, True) into a bool."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "on", "yes"}


def clean_choice(value, field, choices):
    """Return value if it is one of ``choices`` or raise ValidationError."""
    text = str(value).strip()
    if text not in choices:
        raise ValidationError(f"{field} must be one of: {', '.join(choices)}.")
    return text


def clean_date(value, field="Date"):
    try:
        return datetime.strptime(str(value).strip(), DATE_FMT).strftime(DATE_FMT)
    except ValueError:
        raise ValidationError(f"{field} must look like YYYY-MM-DD.") from None


def clean_time(value, field="Time"):
    try:
        return datetime.strptime(str(value).strip(), TIME_FMT).strftime(TIME_FMT)
    except ValueError:
        raise ValidationError(f"{field} must look like HH:MM (24-hour).") from None


def now_stamp():
    return datetime.now().strftime(STAMP_FMT)


def hash_pin(pin, salt=None):
    """Hash a PIN with PBKDF2 and return ``salt$hash``."""
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 50_000)
    return f"{salt}${digest.hex()}"


# --------------------------------------------------------------------------
# Abstract base class for every stored record
# --------------------------------------------------------------------------
class Record(ABC):
    """Anything that is saved to a data file and has a unique ID."""

    ID_PREFIX = "R"
    ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,19}$")

    def __init__(self, record_id):
        self.record_id = record_id

    @property
    def record_id(self):
        return self.__record_id

    @record_id.setter
    def record_id(self, value):
        text = str(value or "").strip().upper()
        if not self.ID_PATTERN.match(text):
            raise ValidationError(
                "ID must be 2-20 letters, digits or dashes (example: D001)."
            )
        self.__record_id = text

    @abstractmethod
    def to_dict(self):
        """Return a JSON-friendly dictionary of this record."""

    @classmethod
    @abstractmethod
    def from_dict(cls, data):
        """Build a record from a dictionary (values are validated)."""

    @abstractmethod
    def summary(self):
        """Return a short one-line description (used in searches/lists)."""

    def matches(self, keyword):
        """True if the keyword appears in the ID or anywhere in the summary."""
        keyword = str(keyword).strip().lower()
        return keyword in self.record_id.lower() or keyword in self.summary().lower()


# --------------------------------------------------------------------------
# Menu and tables
# --------------------------------------------------------------------------
class MenuItem(Record):
    """A drink or snack that customers can order."""

    ID_PREFIX = "D"
    CATEGORIES = ("Cocktails", "Beer", "Spirits", "Non-alcoholic", "Snacks")

    def __init__(self, record_id, name, category, price, stock,
                 low_stock_level=5, available=True):
        super().__init__(record_id)
        self.name = name
        self.category = category
        self.price = price
        self.stock = stock
        self.low_stock_level = low_stock_level
        self.available = available

    @property
    def name(self):
        return self.__name

    @name.setter
    def name(self, value):
        self.__name = clean_text(value, "Item name", 2, 60)

    @property
    def category(self):
        return self.__category

    @category.setter
    def category(self, value):
        self.__category = clean_choice(value, "Category", self.CATEGORIES)

    @property
    def price(self):
        return self.__price

    @price.setter
    def price(self, value):
        self.__price = clean_number(value, "Price", 1, 100_000)

    @property
    def stock(self):
        return self.__stock

    @stock.setter
    def stock(self, value):
        self.__stock = clean_int(value, "Stock")

    @property
    def low_stock_level(self):
        return self.__low_stock_level

    @low_stock_level.setter
    def low_stock_level(self, value):
        self.__low_stock_level = clean_int(value, "Low-stock level", 0, 1000)

    @property
    def available(self):
        return self.__available

    @available.setter
    def available(self, value):
        self.__available = clean_bool(value)

    @property
    def is_low_stock(self):
        return self.stock <= self.low_stock_level

    @property
    def orderable(self):
        return self.available and self.stock > 0

    def take_stock(self, quantity):
        """Remove ``quantity`` from stock or raise OutOfStockError."""
        if quantity > self.stock:
            raise OutOfStockError(
                f"Only {self.stock} left of {self.name} (you asked for {quantity})."
            )
        self.__stock -= quantity

    def return_stock(self, quantity):
        self.__stock += quantity

    def summary(self):
        return f"{self.name} {self.category}"

    def to_dict(self):
        return {"id": self.record_id, "name": self.name, "category": self.category,
                "price": self.price, "stock": self.stock,
                "low_stock_level": self.low_stock_level, "available": self.available}

    @classmethod
    def from_dict(cls, data):
        return cls(data.get("id"), data.get("name"), data.get("category"),
                   data.get("price"), data.get("stock"),
                   data.get("low_stock_level", 5), data.get("available", False))


class Table(Record):
    """A beach-club table that customers pick when they order."""

    ID_PREFIX = "T"
    ZONES = ("Beachfront", "Poolside", "Lounge", "Garden")

    def __init__(self, record_id, seats, zone):
        super().__init__(record_id)
        self.seats = seats
        self.zone = zone

    @property
    def seats(self):
        return self.__seats

    @seats.setter
    def seats(self, value):
        self.__seats = clean_int(value, "Seats", 1, 30)

    @property
    def zone(self):
        return self.__zone

    @zone.setter
    def zone(self, value):
        self.__zone = clean_choice(value, "Zone", self.ZONES)

    def summary(self):
        return f"Table {self.record_id} {self.zone} seats {self.seats}"

    def to_dict(self):
        return {"id": self.record_id, "seats": self.seats, "zone": self.zone}

    @classmethod
    def from_dict(cls, data):
        return cls(data.get("id"), data.get("seats"), data.get("zone"))


# --------------------------------------------------------------------------
# Staff: abstract base + two concrete roles (only Server and Cashier exist)
# --------------------------------------------------------------------------
class Staff(Record, ABC):
    """Abstract staff member. Subclasses decide the role and permissions."""

    ID_PREFIX = "S"

    def __init__(self, record_id, name, pin_hash="", on_duty=False):
        super().__init__(record_id)
        self.name = name
        self.__pin_hash = str(pin_hash)
        self.on_duty = on_duty

    @property
    def name(self):
        return self.__name

    @name.setter
    def name(self, value):
        self.__name = clean_text(value, "Name", 2, 50)

    @property
    def on_duty(self):
        return self.__on_duty

    @on_duty.setter
    def on_duty(self, value):
        self.__on_duty = clean_bool(value)

    PIN_RULE = "PIN must be 4-6 digits."

    def _pin_ok(self, pin):
        """Subclasses may demand a stronger secret (the Owner does)."""
        return pin.isdigit() and 4 <= len(pin) <= 6

    def _set_pin(self, raw_pin):
        pin = str(raw_pin).strip()
        if not self._pin_ok(pin):
            raise ValidationError(self.PIN_RULE)
        self.__pin_hash = hash_pin(pin)

    pin = property(fset=_set_pin, doc="Write-only: assigning hashes the PIN.")

    def check_pin(self, raw_pin):
        """True if ``raw_pin`` matches the stored hash."""
        salt, _, _ = self.__pin_hash.partition("$")
        if not salt:
            return False
        return hmac.compare_digest(hash_pin(str(raw_pin).strip(), salt), self.__pin_hash)

    @property
    @abstractmethod
    def role(self):
        """Role title: 'Server' or 'Cashier'."""

    @abstractmethod
    def permissions(self):
        """Set of permission names this role has."""

    def can(self, permission):
        return permission in self.permissions()

    def summary(self):
        return f"{self.name} {self.role}"

    def to_dict(self):
        return {"id": self.record_id, "name": self.name, "role": self.role,
                "pin_hash": self.__pin_hash, "on_duty": self.on_duty}

    @classmethod
    def from_dict(cls, data):
        staff = cls(data.get("id"), data.get("name"), data.get("pin_hash", ""),
                    data.get("on_duty", False))
        if data.get("pin"):                      # new PIN typed in a form
            staff.pin = data["pin"]
        elif not staff.__pin_hash:
            raise ValidationError("A PIN is required for new staff.")
        return staff


class Server(Staff):
    """Floor staff. Servers only deliver orders assigned to them."""

    @property
    def role(self):
        return "Server"

    def permissions(self):
        return frozenset({"orders.view_own", "orders.serve"})


class Cashier(Staff):
    """Flexible back-office role: runs online orders, payments, stock,
    reservations, staff and reports."""

    @property
    def role(self):
        return "Cashier"

    def permissions(self):
        return frozenset({
            "orders.view_all", "orders.manage", "orders.create", "payments",
            "menu.manage", "tables.manage", "rooms.manage", "packages.manage",
            "reservations.manage", "staff.manage", "reports.view",
        })


class Owner(Staff):
    """The business owner. Signs in only on the private owner site with a
    password (8+ characters), accepts and voids orders and reads all sales."""

    PIN_RULE = "The owner password must be 8-64 characters."

    def _pin_ok(self, pin):
        return 8 <= len(pin) <= 64

    @property
    def role(self):
        return "Owner"

    def permissions(self):
        return frozenset({
            "orders.view_all", "orders.manage", "orders.void", "payments",
            "menu.manage", "reports.view", "owner.site",
        })


STAFF_ROLES = {"Server": Server, "Cashier": Cashier, "Owner": Owner}
# Roles a cashier may create from the staff screen (never an Owner).
FLOOR_ROLES = ("Server", "Cashier")


# --------------------------------------------------------------------------
# Orders
# --------------------------------------------------------------------------
class OrderLine:
    """One drink on an order. Price is copied so later menu edits do not
    change old orders."""

    def __init__(self, item_id, name, unit_price, quantity):
        self.__item_id = str(item_id)
        self.__name = str(name)
        self.__unit_price = clean_number(unit_price, "Unit price", 0)
        self.__quantity = clean_int(quantity, "Quantity", 1, 99)

    item_id = property(lambda self: self.__item_id)
    name = property(lambda self: self.__name)
    unit_price = property(lambda self: self.__unit_price)
    quantity = property(lambda self: self.__quantity)

    @property
    def subtotal(self):
        return round(self.unit_price * self.quantity, 2)

    def to_dict(self):
        return {"item_id": self.item_id, "name": self.name,
                "unit_price": self.unit_price, "quantity": self.quantity}

    @classmethod
    def from_dict(cls, data):
        return cls(data.get("item_id"), data.get("name"),
                   data.get("unit_price"), data.get("quantity"))


class Order(Record):
    """A drink order for one table, handled by one server.

    Payment is either 'Online' (GCash, Maya or card, paid on the website) or
    'Cash' (collected by the cashier).
    """

    ID_PREFIX = "O"
    SOURCES = ("online", "walk-in")
    STATUSES = ("Pending", "Confirmed", "Ready", "Served", "Cancelled", "Voided")
    TRANSITIONS = {
        "Pending": ("Confirmed", "Cancelled"),
        "Confirmed": ("Ready", "Cancelled"),
        "Ready": ("Served", "Cancelled"),
        "Served": (),
        "Cancelled": (),
        "Voided": (),
    }
    PAYMENT_METHODS = ("Online", "Cash")

    def __init__(self, record_id, table_id, server_id, customer_name, lines,
                 source="online", notes="", status="Pending", paid=False,
                 payment_method="Cash", payment_detail="", created_at=None,
                 history=None, void_reason="", voided_by="", voided_at=""):
        super().__init__(record_id)
        self.table_id = table_id
        self.server_id = server_id
        self.customer_name = customer_name
        self.source = source
        self.notes = notes
        self.payment_method = payment_method
        self.__status = clean_choice(status, "Status", self.STATUSES)
        self.__paid = clean_bool(paid)
        self.__payment_detail = str(payment_detail)
        self.__created_at = created_at or now_stamp()
        self.__void_reason = str(void_reason)
        self.__voided_by = str(voided_by)
        self.__voided_at = str(voided_at)
        self.__history = [dict(e) for e in history] if history else [
            {"at": self.__created_at, "event": "Order placed", "by": ""}]
        if not lines:
            raise ValidationError("An order needs at least one item.")
        self.__lines = list(lines)

    @property
    def table_id(self):
        return self.__table_id

    @table_id.setter
    def table_id(self, value):
        self.__table_id = clean_text(value, "Table", 2, 20).upper()

    @property
    def server_id(self):
        return self.__server_id

    @server_id.setter
    def server_id(self, value):
        self.__server_id = clean_text(value, "Server", 2, 20).upper()

    @property
    def customer_name(self):
        return self.__customer_name

    @customer_name.setter
    def customer_name(self, value):
        self.__customer_name = clean_text(value, "Customer name", 2, 50)

    @property
    def source(self):
        return self.__source

    @source.setter
    def source(self, value):
        self.__source = clean_choice(value, "Order source", self.SOURCES)

    @property
    def notes(self):
        return self.__notes

    @notes.setter
    def notes(self, value):
        self.__notes = clean_text(value, "Notes", 0, 150)

    @property
    def payment_method(self):
        return self.__payment_method

    @payment_method.setter
    def payment_method(self, value):
        if getattr(self, "_Order__paid", False):
            raise ValidationError("A paid order cannot change its payment method.")
        self.__payment_method = clean_choice(value, "Payment method", self.PAYMENT_METHODS)

    status = property(lambda self: self.__status)
    paid = property(lambda self: self.__paid)
    payment_detail = property(lambda self: self.__payment_detail)
    created_at = property(lambda self: self.__created_at)
    lines = property(lambda self: tuple(self.__lines))
    void_reason = property(lambda self: self.__void_reason)
    voided_by = property(lambda self: self.__voided_by)
    voided_at = property(lambda self: self.__voided_at)
    history = property(lambda self: tuple(dict(e) for e in self.__history))

    def log(self, event, by=""):
        """Add a line to the order's tracking history."""
        self.__history.append({"at": now_stamp(), "event": str(event)[:120], "by": str(by)[:50]})

    @property
    def date(self):
        return self.created_at[:10]

    @property
    def total(self):
        return round(sum(line.subtotal for line in self.__lines), 2)

    @property
    def is_open(self):
        return self.status not in ("Served", "Cancelled", "Voided")

    @property
    def counts_as_sale(self):
        """Only paid orders that were not cancelled or voided are sales."""
        return self.paid and self.status not in ("Cancelled", "Voided")

    @property
    def awaiting_payment(self):
        """True for an online-payment order that has not been paid yet."""
        return (self.payment_method == "Online" and not self.paid
                and self.status not in ("Cancelled", "Voided"))

    def move_to(self, new_status, by=""):
        """Change status following the allowed flow, or raise ValidationError."""
        if new_status not in self.TRANSITIONS[self.status]:
            raise ValidationError(
                f"An order that is {self.status} cannot become {new_status}."
            )
        if new_status == "Confirmed" and self.awaiting_payment:
            raise ValidationError(
                "This order uses online payment and must be paid before it is confirmed."
            )
        self.__status = new_status
        self.log(f"Order {new_status.lower()}", by)

    def void(self, reason, by):
        """Owner-only cancellation of ANY order, even a served or paid one.

        The reason is required and kept with the order for the audit trail.
        """
        if self.status in ("Cancelled", "Voided"):
            raise ValidationError(f"This order is already {self.status.lower()}.")
        reason = clean_text(reason, "Void reason", 3, 120)
        self.__status = "Voided"
        self.__void_reason, self.__voided_by, self.__voided_at = reason, str(by), now_stamp()
        refund = " Refund due to the guest." if self.paid else ""
        self.log(f"Order voided: {reason}.{refund}", by)

    def mark_paid(self, detail=""):
        """Record payment (online reference or cash received)."""
        if self.status in ("Cancelled", "Voided"):
            raise ValidationError("A cancelled or voided order cannot be paid.")
        if self.paid:
            raise ValidationError("This order is already paid.")
        self.__payment_detail = str(detail)[:80]
        self.__paid = True
        self.log("Payment received", "")

    def summary(self):
        names = " ".join(line.name for line in self.__lines)
        return (f"{self.customer_name} {self.table_id} {self.server_id} "
                f"{self.status} {self.source} {self.payment_method} {names}")

    def to_dict(self):
        return {"id": self.record_id, "table_id": self.table_id,
                "server_id": self.server_id, "customer_name": self.customer_name,
                "source": self.source, "notes": self.notes, "status": self.status,
                "paid": self.paid, "payment_method": self.payment_method,
                "payment_detail": self.payment_detail, "created_at": self.created_at,
                "void_reason": self.void_reason, "voided_by": self.voided_by,
                "voided_at": self.voided_at, "history": self.history,
                "lines": [line.to_dict() for line in self.__lines]}

    @classmethod
    def from_dict(cls, data):
        lines = [OrderLine.from_dict(row) for row in data.get("lines", [])]
        return cls(data.get("id"), data.get("table_id"), data.get("server_id"),
                   data.get("customer_name"), lines, data.get("source", "online"),
                   data.get("notes", ""), data.get("status", "Pending"),
                   data.get("paid", False), data.get("payment_method", "Cash"),
                   data.get("payment_detail", ""), data.get("created_at"),
                   data.get("history"), data.get("void_reason", ""),
                   data.get("voided_by", ""), data.get("voided_at", ""))
