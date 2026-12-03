"""Unit tests. Run:  python -m unittest discover -s tests -v"""

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime

from pistaky.exceptions import (AuthenticationError, DuplicateIDError,
                                OutOfStockError, PaymentError,
                                PermissionDeniedError, RecordNotFoundError,
                                ValidationError)
from pistaky.models import Cashier, Record, Server, Staff
from pistaky.service import ClubService


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.svc = ClubService(self.dir)
        s = self.svc
        s.menu.create({"id": "D001", "name": "Mojito", "category": "Cocktails",
                       "price": 200, "stock": 5, "low_stock_level": 2, "available": "on"})
        s.tables.create({"id": "T01", "seats": 4, "zone": "Poolside"})
        s.staff.create({"id": "CSH01", "role": "Cashier", "name": "Cash Ier", "pin": "1234", "on_duty": "on"})
        s.staff.create({"id": "SRV01", "role": "Server", "name": "Ser Ver", "pin": "1111", "on_duty": "on"})
        self.cashier = s.login("CSH01", "1234")
        self.server = s.login("SRV01", "1111")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def order(self, qty=2, method="Cash", server="ANY"):
        return self.svc.place_order("T01", server, "Guest One", {"D001": str(qty)},
                                    payment_method=method)


class AbstractionAndEncapsulation(BaseCase):
    def test_abstract_classes_cannot_be_created(self):
        with self.assertRaises(TypeError):
            Record("X1")
        with self.assertRaises(TypeError):
            Staff("S1", "Name")

    def test_two_concrete_staff_roles(self):
        self.assertIsInstance(self.cashier, Cashier)
        self.assertIsInstance(self.server, Server)
        self.assertNotEqual(self.cashier.permissions(), self.server.permissions())

    def test_private_attributes_and_validating_setters(self):
        item = self.svc.menu.get("D001")
        with self.assertRaises(ValidationError):
            item.price = -1
        with self.assertRaises(ValidationError):
            item.name = ""
        with self.assertRaises(ValidationError):
            item.category = "Pizza"
        item.price = "250"
        self.assertEqual(item.price, 250.0)

    def test_pin_is_hashed_and_write_only(self):
        self.assertNotIn("1234", json.dumps(self.cashier.to_dict()))
        with self.assertRaises(AttributeError):
            self.cashier.pin
        self.assertTrue(self.cashier.check_pin("1234"))
        self.assertFalse(self.cashier.check_pin("0000"))

    def test_order_state_cannot_be_set_directly(self):
        order = self.order()
        with self.assertRaises(AttributeError):
            order.status = "Served"
        with self.assertRaises(AttributeError):
            order.paid = True


class CrudAndFiles(BaseCase):
    def test_duplicate_id_blocked(self):
        with self.assertRaises(DuplicateIDError):
            self.svc.menu.create({"id": "d001", "name": "Other", "category": "Beer",
                                  "price": 10, "stock": 1, "low_stock_level": 1})

    def test_read_search_update_delete(self):
        menu = self.svc.menu
        self.assertEqual(menu.get("d001").name, "Mojito")
        self.assertEqual([i.record_id for i in menu.search("mojito")], ["D001"])
        self.assertEqual(menu.search("zzz"), [])
        menu.update("D001", {"price": "300"})
        self.assertEqual(menu.get("D001").price, 300)
        with self.assertRaises(ValidationError):
            menu.update("D001", {"price": "abc"})
        self.assertEqual(menu.get("D001").price, 300)        # unchanged after failure
        menu.delete("D001")
        with self.assertRaises(RecordNotFoundError):
            menu.get("D001")

    def test_auto_id(self):
        item = self.svc.menu.create({"name": "Gin", "category": "Spirits", "price": 100,
                                     "stock": 3, "low_stock_level": 1})
        self.assertEqual(item.record_id, "D002")

    def test_data_persists_after_restart(self):
        order = self.order(1, "Online")
        self.svc.pay_online(order.record_id, "GCash", "09171234567")
        again = ClubService(self.dir)
        self.assertEqual(again.menu.get("D001").stock, 4)
        self.assertTrue(again.orders.get(order.record_id).paid)
        self.assertTrue(again.login("SRV01", "1111"))

    def test_missing_file_is_created(self):
        fresh = tempfile.mkdtemp()
        try:
            ClubService(fresh)
            self.assertTrue(os.path.exists(os.path.join(fresh, "menu.json")))
        finally:
            shutil.rmtree(fresh, ignore_errors=True)

    def test_corrupt_file_is_handled(self):
        with open(os.path.join(self.dir, "menu.json"), "w") as handle:
            handle.write("{ this is not json")
        again = ClubService(self.dir)
        self.assertEqual(again.menu.count(), 0)
        self.assertTrue(any("corrupt" in w for w in again.warnings))
        self.assertTrue(any(n.startswith("menu.json.corrupt") for n in os.listdir(self.dir)))

    def test_bad_record_is_skipped_not_fatal(self):
        with open(os.path.join(self.dir, "tables.json"), "w") as handle:
            json.dump([{"id": "T01", "seats": 4, "zone": "Garden"},
                       {"id": "T02", "seats": "many", "zone": "Garden"}], handle)
        self.assertEqual(ClubService(self.dir).tables.count(), 1)


class OrdersAndPermissions(BaseCase):
    def test_order_deducts_stock_and_cancel_restores_it(self):
        order = self.order(2)
        self.assertEqual(self.svc.menu.get("D001").stock, 3)
        self.assertEqual(order.total, 400)
        self.svc.set_order_status(self.cashier, order.record_id, "Cancelled")
        self.assertEqual(self.svc.menu.get("D001").stock, 5)

    def test_out_of_stock(self):
        with self.assertRaises(OutOfStockError):
            self.order(9)
        self.assertEqual(self.svc.menu.get("D001").stock, 5)

    def test_empty_and_invalid_orders(self):
        with self.assertRaises(ValidationError):
            self.svc.place_order("T01", "ANY", "Guest", {"D001": "0"})
        with self.assertRaises(ValidationError):
            self.svc.place_order("T01", "ANY", "Guest", {"D001": "abc"})
        with self.assertRaises(RecordNotFoundError):
            self.svc.place_order("T99", "ANY", "Guest", {"D001": "1"})
        with self.assertRaises(ValidationError):
            self.order(1, "Crypto")

    def test_no_server_on_duty(self):
        self.svc.set_duty(self.cashier, "SRV01", False)
        with self.assertRaises(ValidationError):
            self.order()

    def test_least_busy_server_is_picked(self):
        self.svc.staff.create({"id": "SRV02", "role": "Server", "name": "Other Server", "pin": "2222", "on_duty": "on"})
        first = self.order(1)
        second = self.order(1)
        self.assertNotEqual(first.server_id, second.server_id)

    def test_status_flow_is_enforced(self):
        order = self.order()
        with self.assertRaises(ValidationError):
            self.svc.set_order_status(self.cashier, order.record_id, "Served")

    def test_server_can_only_serve_own_ready_orders(self):
        order = self.order()
        with self.assertRaises(PermissionDeniedError):           # servers cannot confirm
            self.svc.set_order_status(self.server, order.record_id, "Confirmed")
        self.svc.set_order_status(self.cashier, order.record_id, "Confirmed")
        self.svc.set_order_status(self.cashier, order.record_id, "Ready")
        self.svc.set_order_status(self.server, order.record_id, "Served")
        self.assertEqual(self.svc.orders.get(order.record_id).status, "Served")

    def test_server_cannot_use_cashier_features(self):
        for call in (lambda: self.svc.list_records(self.server, "menu"),
                     lambda: self.svc.sales_report(self.server, "2026-11"),
                     lambda: self.svc.dashboard(self.server),
                     lambda: self.svc.list_records(None, "staff"),
                     lambda: self.svc.receive_cash(self.server, "O001")):
            with self.assertRaises(PermissionDeniedError):
                call()

    def test_server_sees_only_own_orders(self):
        self.svc.staff.create({"id": "SRV02", "role": "Server", "name": "Other Server", "pin": "2222", "on_duty": "on"})
        mine = self.order(1, server="SRV01")
        theirs = self.order(1, server="SRV02")
        self.assertEqual([o.record_id for o in self.svc.orders_for(self.server)], [mine.record_id])
        with self.assertRaises(PermissionDeniedError):
            self.svc.order_for(self.server, theirs.record_id)

    def test_login_failures(self):
        with self.assertRaises(AuthenticationError):
            self.svc.login("SRV01", "0000")
        with self.assertRaises(AuthenticationError):
            self.svc.login("NOBODY", "1111")

    def test_cannot_delete_last_cashier_or_self(self):
        with self.assertRaises(ValidationError):
            self.svc.delete_record(self.cashier, "staff", "CSH01")


class Payments(BaseCase):
    def test_online_order_must_be_paid_before_confirming(self):
        order = self.order(1, "Online")
        self.assertTrue(order.awaiting_payment)
        with self.assertRaises(ValidationError):
            self.svc.set_order_status(self.cashier, order.record_id, "Confirmed")
        self.svc.pay_online(order.record_id, "Maya", "0917 123 4567")
        self.svc.set_order_status(self.cashier, order.record_id, "Confirmed")

    def test_online_payment_validation(self):
        order = self.order(1, "Online")
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "GCash", "12345")
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "Card", "1234 5678 9012 3456")
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "Bitcoin", "09171234567")
        paid = self.svc.pay_online(order.record_id, "Card", "4242 4242 4242 4242")
        self.assertTrue(paid.paid)
        self.assertIn("4242", paid.payment_detail)
        self.assertNotIn("4242 4242 4242 4242", paid.payment_detail)   # full number never stored
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "GCash", "09171234567")

    def test_cash_orders_do_not_need_prepayment(self):
        order = self.order(1, "Cash")
        self.svc.set_order_status(self.cashier, order.record_id, "Confirmed")
        with self.assertRaises(PaymentError):
            self.svc.pay_online(order.record_id, "GCash", "09171234567")

    def test_cashier_records_cash_and_can_switch_unpaid_online_to_cash(self):
        order = self.order(1, "Online")
        paid = self.svc.receive_cash(self.cashier, order.record_id)
        self.assertEqual((paid.payment_method, paid.paid), ("Cash", True))
        with self.assertRaises(ValidationError):
            self.svc.receive_cash(self.cashier, order.record_id)

    def test_report_splits_cash_and_online(self):
        online = self.order(2, "Online")
        self.svc.pay_online(online.record_id, "GCash", "09171234567")
        cash = self.order(1, "Cash")
        self.svc.receive_cash(self.cashier, cash.record_id)
        unpaid = self.order(1, "Cash")
        report = self.svc.sales_report(self.cashier, datetime.now().strftime("%Y-%m-%d"))
        self.assertEqual((report["online"], report["cash"], report["total"]), (400, 200, 600))
        path = self.svc.export_sales_csv(self.cashier, datetime.now().strftime("%Y-%m"))
        self.assertTrue(os.path.exists(path))
        with self.assertRaises(ValidationError):
            self.svc.sales_report(self.cashier, "junk")


if __name__ == "__main__":
    unittest.main()
