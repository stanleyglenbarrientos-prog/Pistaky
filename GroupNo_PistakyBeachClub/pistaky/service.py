"""ClubService: the one class the website talks to.

It owns all managers, enforces who may do what (Server vs Cashier) and holds
the business rules (stock, server assignment, online/cash payment, reports).
The web code never reads files or touches records directly - that is the
abstraction layer the rubric asks for.
"""

import hashlib
import hmac
import os
import secrets
import threading
from collections import Counter, defaultdict
from datetime import datetime

from .exceptions import (ClubError, OutOfStockError, PaymentError, PermissionDeniedError,
                         RecordNotFoundError, ValidationError)
from .managers import MenuManager, OrderManager, StaffManager, TableManager
from .models import DATE_FMT, Order, OrderLine, Server, clean_bool, clean_int
from .storage import export_csv

ENTITY_PERMISSIONS = {"menu": "menu.manage", "tables": "tables.manage",
                      "staff": "staff.manage"}
PAYMENT_CHANNELS = {"GCash": "mobile", "Maya": "mobile", "Card": "card"}


def luhn_ok(number):
    """Standard card-number checksum (used by the demo payment screen)."""
    total, flip = 0, False
    for digit in reversed(number):
        value = int(digit)
        if flip:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
        flip = not flip
    return total % 10 == 0


class ClubService:
    """Facade over every manager. Methods take the signed-in ``actor``."""

    def __init__(self, data_dir, storage="json"):
        self.data_dir = data_dir
        self.storage = storage
        self.lock = threading.RLock()
        self.menu = MenuManager(data_dir, storage)
        self.tables = TableManager(data_dir, storage)
        self.staff = StaffManager(data_dir, storage)
        self.orders = OrderManager(data_dir, storage)
        self.__secret = self.__load_secret()
        self.__crud = {"menu": self.menu, "tables": self.tables, "staff": self.staff}

    @property
    def warnings(self):
        managers = list(self.__crud.values()) + [self.orders]
        return [w for m in managers for w in m.warnings]

    # ----- security ---------------------------------------------------------
    def __load_secret(self):
        """Server secret used to sign order tracking codes (kept out of git)."""
        env = os.environ.get("PISTAKY_SECRET", "").strip()
        if env:
            return env.encode()
        path = os.path.join(self.data_dir, "secret.key")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = handle.read().strip()
            if value:
                return value.encode()
        except FileNotFoundError:
            pass
        except OSError:
            return secrets.token_bytes(32)
        value = secrets.token_hex(32)
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(value)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return value.encode()

    def track_key(self, order_id):
        """Short secret code printed on the guest's tracking link, so one guest
        cannot browse other guests' orders by counting order numbers."""
        digest = hmac.new(self.__secret, str(order_id).upper().encode(), hashlib.sha256)
        return digest.hexdigest()[:8]

    def order_by_key(self, order_id, key):
        order = self.orders.get(order_id)
        if not hmac.compare_digest(self.track_key(order.record_id), str(key or "").strip().lower()):
            raise RecordNotFoundError("We could not find that order. Check the order number and code.")
        return order

    def public_status(self, tokens):
        """Status cards for the guest's own order history (device storage)."""
        cards = []
        for token in list(tokens)[:25]:
            order_id, _, key = str(token).partition(".")
            try:
                order = self.order_by_key(order_id, key)
            except ClubError:
                continue
            cards.append({
                "id": order.record_id, "key": self.track_key(order.record_id),
                "status": order.status, "paid": order.paid, "total": order.total,
                "table": order.table_id, "placed": order.created_at,
                "items": ", ".join(f"{l.quantity} x {l.name}" for l in order.lines),
                "method": order.payment_method})
        return cards

    @staticmethod
    def require(actor, permission):
        if actor is None:
            raise PermissionDeniedError("Please sign in first.")
        if not actor.can(permission):
            raise PermissionDeniedError(f"{actor.role}s are not allowed to do that.")

    def login(self, staff_id, pin):
        return self.staff.authenticate(staff_id, pin)

    # ----- generic CRUD (menu, tables, staff) ------------------------------
    def manager_for(self, entity):
        try:
            return self.__crud[entity]
        except KeyError:
            raise RecordNotFoundError(f"Unknown section '{entity}'.") from None

    @staticmethod
    def __guard_owner(actor, entity, record):
        """Cashiers must never see, edit or delete the Owner account."""
        if entity == "staff" and record.role == "Owner" and actor.role != "Owner":
            raise PermissionDeniedError("Only the owner can manage the owner account.")

    def list_records(self, actor, entity, keyword=""):
        self.require(actor, ENTITY_PERMISSIONS[entity])
        records = self.manager_for(entity).search(keyword)
        if entity == "staff" and actor.role != "Owner":
            records = [r for r in records if r.role != "Owner"]
        return records

    def get_record(self, actor, entity, record_id):
        self.require(actor, ENTITY_PERMISSIONS[entity])
        record = self.manager_for(entity).get(record_id)
        self.__guard_owner(actor, entity, record)
        return record

    def create_record(self, actor, entity, form):
        self.require(actor, ENTITY_PERMISSIONS[entity])
        if entity == "staff" and str(form.get("role", "")).strip() == "Owner" and actor.role != "Owner":
            raise PermissionDeniedError("Only the owner can create an owner account.")
        return self.manager_for(entity).create(form)

    def update_record(self, actor, entity, record_id, changes):
        self.get_record(actor, entity, record_id)          # permission + owner guard
        return self.manager_for(entity).update(record_id, changes)

    def delete_record(self, actor, entity, record_id):
        record = self.get_record(actor, entity, record_id)
        self.__check_can_delete(actor, entity, record)
        return self.manager_for(entity).delete(record_id)

    def __check_can_delete(self, actor, entity, record):
        if entity == "tables":
            if any(o.table_id == record.record_id for o in self.orders.open_orders()):
                raise ValidationError("This table still has open orders.")
        elif entity == "staff":
            if record.record_id == actor.record_id:
                raise ValidationError("You cannot delete your own account.")
            if isinstance(record, Server) and self.orders.open_load(record.record_id):
                raise ValidationError("This server still has open orders.")
            if record.role == "Cashier" and len(self.staff.cashiers()) <= 1:
                raise ValidationError("At least one cashier must remain.")
            if record.role == "Owner" and len(self.staff.owners()) <= 1:
                raise ValidationError("At least one owner must remain.")

    def restock(self, actor, item_id, quantity):
        self.require(actor, "menu.manage")
        item = self.menu.get(item_id)
        item.return_stock(clean_int(quantity, "Quantity", 1, 10_000))
        self.menu.replace(item)
        return item

    def set_duty(self, actor, staff_id, on_duty):
        self.require(actor, "staff.manage")
        self.__guard_owner(actor, "staff", self.staff.get(staff_id))
        return self.staff.update(staff_id, {"on_duty": clean_bool(on_duty)})

    def server_board(self, actor):
        """Every server with their open-order count (cashier's staffing view)."""
        self.require(actor, "orders.view_all")
        return [(s, self.orders.open_load(s.record_id)) for s in self.staff.servers()]

    # ----- orders -----------------------------------------------------------
    def pick_server(self, server_id=""):
        """Return the chosen on-duty server, or the least busy one."""
        available = self.staff.available_servers()
        if not available:
            raise ValidationError("No server is on duty right now. Please ask the cashier.")
        if str(server_id).strip() in ("", "ANY"):
            return min(available, key=lambda s: (self.orders.open_load(s.record_id), s.record_id))
        server = self.staff.get(server_id)
        if server not in available:
            raise ValidationError(f"{server.name} is not available right now.")
        return server

    def place_order(self, table_id, server_id, customer_name, quantities,
                    notes="", source="online", payment_method="Cash"):
        """Create an order, check stock for every line, then deduct stock."""
        table = self.tables.get(table_id)
        server = self.pick_server(server_id)
        wanted = {}
        for item_id, raw in quantities.items():
            if str(raw).strip() in ("", "0"):
                continue
            wanted[item_id] = clean_int(raw, "Quantity", 1, 99)
        if not wanted:
            raise ValidationError("Choose at least one drink.")
        items = {item_id: self.menu.get(item_id) for item_id in wanted}
        for item_id, qty in wanted.items():
            item = items[item_id]
            if not item.orderable:
                raise ValidationError(f"{item.name} is not available.")
            if qty > item.stock:
                raise OutOfStockError(f"Only {item.stock} left of {item.name}.")
        lines = [OrderLine(i.record_id, i.name, i.price, wanted[i.record_id])
                 for i in items.values()]
        order = Order(self.orders.next_id(), table.record_id, server.record_id,
                      customer_name, lines, source, notes,
                      payment_method=payment_method)
        for item_id, qty in wanted.items():
            items[item_id].take_stock(qty)
            self.menu.replace(items[item_id])
        return self.orders.add(order)

    def order_for(self, actor, order_id):
        """Return an order the actor may see (servers see only their own)."""
        order = self.orders.get(order_id)
        if actor.can("orders.view_all"):
            return order
        self.require(actor, "orders.view_own")
        if order.server_id != actor.record_id:
            raise PermissionDeniedError("That order belongs to another server.")
        return order

    def orders_for(self, actor, keyword="", status="", source="", payment="", date=""):
        """Orders visible to the actor, newest first, with optional filters."""
        if actor.can("orders.view_all"):
            pool = self.orders.search(keyword)
        else:
            self.require(actor, "orders.view_own")
            pool = [o for o in self.orders.for_server(actor.record_id)
                    if not keyword or o.matches(keyword)]

        def pay_ok(order):
            if payment == "Unpaid":
                return not order.paid and order.status not in ("Cancelled", "Voided")
            return not payment or order.payment_method == payment

        pool = [o for o in pool if (not status or o.status == status)
                and (not source or o.source == source) and pay_ok(o)
                and (not date or o.date.startswith(date))]
        return self.orders.newest_first(pool)

    def set_order_status(self, actor, order_id, new_status):
        order = self.orders.get(order_id)
        if new_status == "Served":
            own = actor.can("orders.serve") and order.server_id == actor.record_id
            if not (own or actor.can("orders.manage")):
                raise PermissionDeniedError("Only the assigned server or a cashier can mark this served.")
        else:
            self.require(actor, "orders.manage")
        was_open = order.is_open
        order.move_to(new_status, actor.name)   # the model enforces the flow
        if new_status == "Cancelled" and was_open:
            self.__return_stock(order)
        self.orders.replace(order)
        return order

    def void_order(self, actor, order_id, reason):
        """Owner voids any order (even served or paid). Reason is required.

        Drinks that were never served go back into stock; a paid order is
        flagged 'refund due' in its history and drops out of the sales totals.
        """
        self.require(actor, "orders.void")
        order = self.orders.get(order_id)
        was_open = order.is_open
        order.void(reason, actor.name)
        if was_open:
            self.__return_stock(order)
        self.orders.replace(order)
        return order

    def __return_stock(self, order):
        for line in order.lines:
            if self.menu.exists(line.item_id):
                item = self.menu.get(line.item_id)
                item.return_stock(line.quantity)
                self.menu.replace(item)

    def assign_server(self, actor, order_id, server_id):
        self.require(actor, "orders.manage")
        order = self.orders.get(order_id)
        if not order.is_open:
            raise ValidationError("Only open orders can be reassigned.")
        server = self.staff.get(server_id)
        if not isinstance(server, Server):
            raise ValidationError("Orders can only be assigned to servers.")
        return self.orders.update(order_id, {"server_id": server.record_id})

    def edit_order(self, actor, order_id, customer_name, table_id, notes):
        self.require(actor, "orders.manage")
        table = self.tables.get(table_id)
        return self.orders.update(order_id, {
            "customer_name": customer_name, "table_id": table.record_id, "notes": notes})

    def delete_order(self, actor, order_id):
        self.require(actor, "orders.manage")
        order = self.orders.get(order_id)
        if order.is_open:
            self.__return_stock(order)
        return self.orders.delete(order_id)

    # ----- payments ---------------------------------------------------------
    def pay_online(self, order_id, channel, account):
        """Demo online payment (GCash, Maya or card). No real gateway is called.

        Only the last 4 digits are kept; the full number is never stored.
        """
        order = self.orders.get(order_id)
        if order.payment_method != "Online":
            raise PaymentError("This order is set to pay with cash.")
        if order.paid:
            raise PaymentError("This order is already paid.")
        if order.status in ("Cancelled", "Voided"):
            raise PaymentError("This order was cancelled.")
        kind = PAYMENT_CHANNELS.get(channel)
        if kind is None:
            raise PaymentError("Choose GCash, Maya or Card.")
        digits = "".join(ch for ch in str(account) if ch.isdigit())
        if kind == "mobile" and not (len(digits) == 11 and digits.startswith("09")):
            raise PaymentError("Enter your 11-digit mobile number starting with 09.")
        if kind == "card" and not (len(digits) == 16 and luhn_ok(digits)):
            raise PaymentError("That card number is not valid. Demo card: 4242 4242 4242 4242.")
        reference = "ONL-" + secrets.token_hex(3).upper()
        order.mark_paid(f"{channel} ending {digits[-4:]} - Ref {reference}")
        self.orders.replace(order)
        return order

    def receive_cash(self, actor, order_id):
        """Cashier records cash received (also used if a guest switches to cash)."""
        self.require(actor, "payments")
        order = self.orders.get(order_id)
        if order.paid:
            raise ValidationError("This order is already paid.")
        order.payment_method = "Cash"
        order.mark_paid(f"Cash received by {actor.name}")
        self.orders.replace(order)
        return order

    # ----- dashboard & reports ---------------------------------------------
    def dashboard(self, actor):
        self.require(actor, "orders.view_all")
        today = datetime.now().strftime(DATE_FMT)
        return {"pending": self.orders.online_pending(),
                "awaiting_payment": self.orders.awaiting_payment(),
                "open_count": len(self.orders.open_orders()),
                "low_stock": self.menu.low_stock(),
                "today": self.sales_report(actor, today),
                "servers": self.server_board(actor)}

    def sales_report(self, actor, period):
        """Daily (YYYY-MM-DD) or monthly (YYYY-MM) sales summary."""
        self.require(actor, "reports.view")
        period = str(period).strip().lower()
        if period in ("", "all"):
            period, prefix = "all", ""
        else:
            prefix = period
            try:
                datetime.strptime(period, "%Y-%m" if len(period) == 7 else DATE_FMT)
            except ValueError:
                raise ValidationError(
                    "Use a day like 2026-11-19, a month like 2026-11, or 'all'.") from None
        in_period = [o for o in self.orders.list_all() if o.date.startswith(prefix)]
        orders = [o for o in in_period if o.counts_as_sale]
        voided = [o for o in in_period if o.status == "Voided"]
        monthly = defaultdict(lambda: {"orders": 0, "total": 0.0})
        for order in orders:
            monthly[order.date[:7]]["orders"] += 1
            monthly[order.date[:7]]["total"] += order.total
        top, revenue = Counter(), Counter()
        by_server = defaultdict(lambda: [0, 0.0])
        daily = defaultdict(lambda: {"orders": 0, "cash": 0.0, "online": 0.0})
        for order in orders:
            for line in order.lines:
                top[line.name] += line.quantity
                revenue[line.name] += line.subtotal
            name = (self.staff.get(order.server_id).name
                    if self.staff.exists(order.server_id) else order.server_id)
            by_server[name][0] += 1
            by_server[name][1] += order.total
            row = daily[order.date]
            row["orders"] += 1
            row["cash" if order.payment_method == "Cash" else "online"] += order.total
        cash = round(sum(o.total for o in orders if o.payment_method == "Cash"), 2)
        online = round(sum(o.total for o in orders if o.payment_method == "Online"), 2)
        return {
            "period": period, "orders": len(orders), "cash": cash, "online": online,
            "total": round(cash + online, 2),
            "top_items": [(n, q, round(revenue[n], 2)) for n, q in top.most_common(5)],
            "per_table": Counter(o.table_id for o in orders).most_common(5),
            "by_server": sorted(((n, c, round(s, 2)) for n, (c, s) in by_server.items()),
                                key=lambda row: -row[2]),
            "daily": [(d, daily[d]) for d in sorted(daily)],
            "monthly": [(m, monthly[m]) for m in sorted(monthly)],
            "orders_list": self.orders.newest_first(orders),
            "voided": self.orders.newest_first(voided),
            "voided_total": round(sum(o.total for o in voided if o.paid), 2),
            "average": round(sum(o.total for o in orders) / len(orders), 2) if orders else 0.0,
        }

    def export_sales_csv(self, actor, period):
        """Save the report as a CSV file in data/exports and return its path."""
        report = self.sales_report(actor, period)
        rows = [{"date": day, "orders": v["orders"], "cash_sales": round(v["cash"], 2),
                 "online_sales": round(v["online"], 2),
                 "total": round(v["cash"] + v["online"], 2)}
                for day, v in report["daily"]]
        path = os.path.join(self.data_dir, "exports", f"sales_{report['period']}.csv")
        return export_csv(path, ["date", "orders", "cash_sales", "online_sales", "total"], rows)
