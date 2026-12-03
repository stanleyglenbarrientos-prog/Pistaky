"""Owner role, void, order history, tracking codes, sales and SQLite storage."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime

from pistaky.exceptions import (DataFileError, PermissionDeniedError,
                                RecordNotFoundError, ValidationError)
from pistaky.managers import MenuManager
from pistaky.service import ClubService
from pistaky.storage import SqliteRepository, backup_database
from tests.test_core import BaseCase


class OwnerCase(BaseCase):
    def setUp(self):
        super().setUp()
        self.svc.staff.create({"id": "OWN01", "role": "Owner", "name": "The Owner",
                               "pin": "correct-horse-9"})
        self.owner = self.svc.login("OWN01", "correct-horse-9")

    def paid_served(self, qty=1):
        order = self.order(qty)
        self.svc.receive_cash(self.cashier, order.record_id)
        for status in ("Confirmed", "Ready", "Served"):
            self.svc.set_order_status(self.cashier, order.record_id, status)
        return self.svc.orders.get(order.record_id)


class OwnerRole(OwnerCase):
    def test_owner_password_must_be_strong(self):
        with self.assertRaises(ValidationError):
            self.svc.staff.create({"id": "OWN02", "role": "Owner", "name": "Weak", "pin": "1234"})

    def test_only_owner_can_void(self):
        order = self.order()
        for actor in (self.cashier, self.server):
            with self.assertRaises(PermissionDeniedError):
                self.svc.void_order(actor, order.record_id, "testing")
        self.svc.void_order(self.owner, order.record_id, "wrong table")
        self.assertEqual(self.svc.orders.get(order.record_id).status, "Voided")

    def test_void_open_order_returns_stock(self):
        order = self.order(2)
        self.assertEqual(self.svc.menu.get("D001").stock, 3)
        self.svc.void_order(self.owner, order.record_id, "guest left")
        self.assertEqual(self.svc.menu.get("D001").stock, 5)

    def test_void_served_paid_order_keeps_stock_and_leaves_sales(self):
        order = self.paid_served(2)
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertEqual(self.svc.sales_report(self.owner, today)["total"], 400)
        self.svc.void_order(self.owner, order.record_id, "drink was warm")
        report = self.svc.sales_report(self.owner, today)
        self.assertEqual(report["total"], 0)
        self.assertEqual(len(report["voided"]), 1)
        self.assertEqual(report["voided_total"], 400)
        self.assertEqual(self.svc.menu.get("D001").stock, 3)       # already consumed
        voided = self.svc.orders.get(order.record_id)
        self.assertEqual(voided.voided_by, "The Owner")
        self.assertIn("Refund due", voided.history[-1]["event"])

    def test_void_needs_reason_and_cannot_repeat(self):
        order = self.order()
        with self.assertRaises(ValidationError):
            self.svc.void_order(self.owner, order.record_id, "  ")
        self.svc.void_order(self.owner, order.record_id, "duplicate order")
        with self.assertRaises(ValidationError):
            self.svc.void_order(self.owner, order.record_id, "again please")

    def test_voided_order_is_closed(self):
        order = self.order(1, "Online")
        self.svc.void_order(self.owner, order.record_id, "duplicate order")
        from pistaky.exceptions import PaymentError
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "GCash", "09171234567")
        with self.assertRaises(ValidationError):
            self.svc.set_order_status(self.cashier, order.record_id, "Confirmed")

    def test_owner_accepts_orders(self):
        order = self.order()
        self.svc.set_order_status(self.owner, order.record_id, "Confirmed")
        self.assertEqual(self.svc.orders.get(order.record_id).status, "Confirmed")

    def test_cashier_cannot_touch_owner_account(self):
        with self.assertRaises(PermissionDeniedError):
            self.svc.get_record(self.cashier, "staff", "OWN01")
        with self.assertRaises(PermissionDeniedError):
            self.svc.update_record(self.cashier, "staff", "OWN01", {"pin": "hijacked-123"})
        with self.assertRaises(PermissionDeniedError):
            self.svc.delete_record(self.cashier, "staff", "OWN01")
        with self.assertRaises(PermissionDeniedError):
            self.svc.set_duty(self.cashier, "OWN01", "on")
        with self.assertRaises(PermissionDeniedError):
            self.svc.create_record(self.cashier, "staff", {"id": "OWN09", "role": "Owner",
                                                           "name": "Sneaky", "pin": "sneaky-pass-1"})
        listed = [s.record_id for s in self.svc.list_records(self.cashier, "staff")]
        self.assertNotIn("OWN01", listed)
        self.assertTrue(self.svc.login("OWN01", "correct-horse-9"))   # password unchanged


class HistoryAndTracking(OwnerCase):
    def test_order_history_records_every_step(self):
        order = self.paid_served()
        events = [e["event"] for e in order.history]
        self.assertEqual(events, ["Order placed", "Payment received", "Order confirmed",
                                  "Order ready", "Order served"])
        self.assertEqual(order.history[2]["by"], "Cash Ier")

    def test_history_survives_restart(self):
        order = self.paid_served()
        again = ClubService(self.dir)
        self.assertEqual(len(again.orders.get(order.record_id).history), 5)

    def test_old_orders_without_history_still_load(self):
        order = self.order()
        data = order.to_dict()
        del data["history"]
        from pistaky.models import Order
        self.assertEqual(Order.from_dict(data).history[0]["event"], "Order placed")

    def test_tracking_code_required(self):
        order = self.order()
        key = self.svc.track_key(order.record_id)
        self.assertEqual(self.svc.order_by_key(order.record_id, key).record_id, order.record_id)
        for bad in ("", "wrongkey", key[:-1] + ("0" if key[-1] != "0" else "1")):
            with self.assertRaises(RecordNotFoundError):
                self.svc.order_by_key(order.record_id, bad)

    def test_tracking_code_is_stable_after_restart(self):
        order = self.order()
        self.assertEqual(ClubService(self.dir).track_key(order.record_id),
                         self.svc.track_key(order.record_id))

    def test_public_status_only_answers_for_valid_codes(self):
        order = self.order()
        good = f"{order.record_id}.{self.svc.track_key(order.record_id)}"
        cards = self.svc.public_status([good, f"{order.record_id}.nope", "O999.abc"])
        self.assertEqual([c["id"] for c in cards], [order.record_id])


class Sales(OwnerCase):
    def test_all_time_and_today_sales(self):
        self.paid_served(1)
        self.paid_served(2)
        unpaid = self.order(1)
        everything = self.svc.sales_report(self.owner, "all")
        today = self.svc.sales_report(self.owner, datetime.now().strftime("%Y-%m-%d"))
        self.assertEqual(everything["total"], 600)
        self.assertEqual(today["orders"], 2)
        self.assertEqual(everything["average"], 300)
        self.assertEqual(len(everything["monthly"]), 1)
        self.assertNotIn(unpaid.record_id, [o.record_id for o in everything["orders_list"]])

    def test_server_cannot_read_sales(self):
        with self.assertRaises(PermissionDeniedError):
            self.svc.sales_report(self.server, "all")

    def test_bad_period(self):
        with self.assertRaises(ValidationError):
            self.svc.sales_report(self.owner, "yesterday")

    def test_orders_can_be_filtered_by_date(self):
        order = self.order()
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertEqual([o.record_id for o in self.svc.orders_for(self.owner, date=today)], [order.record_id])
        self.assertEqual(self.svc.orders_for(self.owner, date="2000-01-01"), [])


class SqliteStorage(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_data_persists_and_matches_json_behaviour(self):
        svc = ClubService(self.dir, "sqlite")
        svc.menu.create({"id": "D001", "name": "Mojito", "category": "Cocktails", "price": 200,
                         "stock": 5, "low_stock_level": 2, "available": "on"})
        again = ClubService(self.dir, "sqlite")
        self.assertEqual(again.menu.get("D001").name, "Mojito")
        again.menu.delete("D001")
        self.assertEqual(ClubService(self.dir, "sqlite").menu.count(), 0)

    def test_old_json_files_are_imported_once(self):
        old = ClubService(self.dir, "json")
        old.menu.create({"id": "D001", "name": "Mojito", "category": "Cocktails", "price": 200,
                         "stock": 5, "low_stock_level": 2, "available": "on"})
        live = ClubService(self.dir, "sqlite")
        self.assertEqual(live.menu.count(), 1)
        live.menu.delete("D001")                       # deleting everything must not re-import
        self.assertEqual(ClubService(self.dir, "sqlite").menu.count(), 0)

    def test_backup_is_a_working_database(self):
        svc = ClubService(self.dir, "sqlite")
        svc.tables.create({"id": "T01", "seats": 4, "zone": "Poolside"})
        path = backup_database(self.dir)
        copy = SqliteRepository(path, "tables")
        self.assertEqual(len(copy.load()), 1)

    def test_backup_without_database_is_a_clean_error(self):
        with self.assertRaises(DataFileError):
            backup_database(self.dir)

    def test_unreadable_database_is_a_clean_error(self):
        with open(os.path.join(self.dir, "pistaky.db"), "wb") as handle:
            handle.write(b"this is not a database" * 50)
        with self.assertRaises(DataFileError):
            ClubService(self.dir, "sqlite")


if __name__ == "__main__":
    unittest.main()
