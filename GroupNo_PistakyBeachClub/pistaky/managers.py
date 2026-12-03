"""Managers hide how records are stored, searched and saved.

``BaseManager`` is abstract and holds all the CRUD logic once. Each concrete
manager only says which record class it handles and adds its own queries, so
the web layer never touches files or dictionaries directly.
"""

from abc import ABC, abstractmethod

from .exceptions import (AuthenticationError, DuplicateIDError,
                         RecordNotFoundError, ValidationError)
from .models import STAFF_ROLES, Cashier, MenuItem, Order, Server, Table
from .storage import make_repository


class BaseManager(ABC):
    """Generic CRUD over one kind of Record, saved through a Repository."""

    FILENAME = "records.json"
    ID_WIDTH = 3

    def __init__(self, data_dir, storage="json"):
        self._repo = make_repository(data_dir, self.FILENAME, storage)
        self._records = {}
        self.skipped = 0
        self._load()

    @property
    @abstractmethod
    def record_class(self):
        """The Record subclass this manager stores."""

    @property
    def warnings(self):
        return self._repo.warnings

    # ----- loading / saving -------------------------------------------------
    def _build(self, data):
        return self.record_class.from_dict(data)

    def _load(self):
        for row in self._repo.load():
            try:
                record = self._build(row)
            except (ValidationError, KeyError, TypeError, AttributeError):
                self.skipped += 1          # one bad row must not stop startup
                continue
            self._records[record.record_id] = record
        if self.skipped:
            self._repo.warnings.append(
                f"{self.FILENAME}: skipped {self.skipped} unreadable record(s).")

    def _save(self):
        self._repo.save([r.to_dict() for r in self.list_all()])

    # ----- CRUD -------------------------------------------------------------
    def next_id(self):
        """Next free ID such as D011 (prefix + zero-padded number)."""
        prefix = self.record_class.ID_PREFIX
        numbers = [int(rid[len(prefix):]) for rid in self._records
                   if rid.startswith(prefix) and rid[len(prefix):].isdigit()]
        return f"{prefix}{max(numbers, default=0) + 1:0{self.ID_WIDTH}d}"

    def create(self, data):
        """CREATE from a dict/form. Blank ``id`` means auto-generate."""
        data = dict(data)
        data["id"] = str(data.get("id", "")).strip() or self.next_id()
        return self.add(self._build(data))

    def add(self, record):
        if record.record_id in self._records:
            raise DuplicateIDError(f"ID {record.record_id} is already used.")
        self._check_unique(record)
        self._records[record.record_id] = record
        self._save()
        return record

    def get(self, record_id):
        """READ one record by ID."""
        key = str(record_id).strip().upper()
        try:
            return self._records[key]
        except KeyError:
            raise RecordNotFoundError(f"No record with ID {key}.") from None

    def exists(self, record_id):
        return str(record_id).strip().upper() in self._records

    def list_all(self):
        return [self._records[key] for key in sorted(self._records)]

    def search(self, keyword):
        """READ by ID or keyword. A blank keyword returns everything."""
        keyword = str(keyword or "").strip()
        if not keyword:
            return self.list_all()
        return [r for r in self.list_all() if r.matches(keyword)]

    def update(self, record_id, changes):
        """UPDATE: apply changes to a copy first so a bad value changes nothing."""
        original = self.get(record_id)
        draft = self._build(original.to_dict())
        for field, value in changes.items():
            try:
                setattr(draft, field, value)       # setters validate
            except AttributeError:
                raise ValidationError(f"'{field}' cannot be edited.") from None
        self._check_unique(draft, ignore_id=original.record_id)
        self._records[original.record_id] = draft
        self._save()
        return draft

    def replace(self, record):
        """Store a record object that was changed in place (used by orders)."""
        self.get(record.record_id)
        self._records[record.record_id] = record
        self._save()

    def delete(self, record_id):
        """DELETE one record."""
        record = self.get(record_id)
        del self._records[record.record_id]
        self._save()
        return record

    def count(self):
        return len(self._records)

    def _check_unique(self, record, ignore_id=None):
        """Hook for extra uniqueness rules; subclasses may override."""


class MenuManager(BaseManager):
    FILENAME = "menu.json"

    @property
    def record_class(self):
        return MenuItem

    def orderable(self):
        return [item for item in self.list_all() if item.orderable]

    def low_stock(self):
        return [item for item in self.list_all() if item.is_low_stock]

    def _check_unique(self, record, ignore_id=None):
        for other in self._records.values():
            if other.record_id != ignore_id and other.name.lower() == record.name.lower():
                raise DuplicateIDError(f"A menu item named '{record.name}' already exists.")


class TableManager(BaseManager):
    FILENAME = "tables.json"
    ID_WIDTH = 2

    @property
    def record_class(self):
        return Table


class StaffManager(BaseManager):
    FILENAME = "staff.json"

    @property
    def record_class(self):
        return Server

    def _build(self, data):
        role = str(data.get("role", "")).strip()
        if role not in STAFF_ROLES:
            raise ValidationError("Role must be Server or Cashier.")
        return STAFF_ROLES[role].from_dict(data)

    def owners(self):
        return [s for s in self.list_all() if s.role == "Owner"]

    def servers(self):
        return [s for s in self.list_all() if isinstance(s, Server)]

    def cashiers(self):
        return [s for s in self.list_all() if isinstance(s, Cashier)]

    def available_servers(self):
        return [s for s in self.servers() if s.on_duty]

    def authenticate(self, staff_id, pin):
        """Return the staff member if the ID and PIN match."""
        try:
            staff = self.get(staff_id)
        except RecordNotFoundError:
            raise AuthenticationError("Wrong staff ID or PIN.") from None
        if not staff.check_pin(pin):
            raise AuthenticationError("Wrong staff ID or PIN.")
        return staff


class OrderManager(BaseManager):
    FILENAME = "orders.json"

    @property
    def record_class(self):
        return Order

    def newest_first(self, orders=None):
        orders = self.list_all() if orders is None else orders
        return sorted(orders, key=lambda o: (o.created_at, o.record_id), reverse=True)

    def for_server(self, server_id):
        return [o for o in self.list_all() if o.server_id == server_id.upper()]

    def open_orders(self):
        return [o for o in self.list_all() if o.is_open]

    def online_pending(self):
        return [o for o in self.list_all() if o.source == "online" and o.status == "Pending"]

    def awaiting_payment(self):
        return [o for o in self.list_all() if o.awaiting_payment]

    def on_date(self, date):
        return [o for o in self.list_all() if o.date == date]

    def by_ids(self, ids):
        return [self._records[i] for i in (str(x).upper() for x in ids) if i in self._records]

    def open_load(self, server_id):
        """How many unfinished orders a server currently has."""
        return sum(1 for o in self.for_server(server_id) if o.is_open)
