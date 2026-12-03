"""Website tests: call WebApp.handle() directly (no network needed) plus one
real-socket test of the split public/private deployment."""

import json
import re
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from pistaky.service import ClubService
from pistaky.web import server as web
from pistaky.web.server import WebApp, make_handler

HOST = {"Host": "club.test", "Origin": "http://club.test"}


class Browser:
    """A tiny cookie-keeping client for one WebApp."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def request(self, method, path, form=None, headers=None):
        body = "&".join(f"{k}={v}" for k, v in (form or {}).items())
        cookie = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        res = self.app.handle(method, path, body, cookie, dict(HOST, **(headers or {})), "1.2.3.4")
        for name, value in res.headers:
            if name == "Set-Cookie":
                key, _, rest = value.partition("=")
                val = rest.split(";")[0]
                if val:
                    self.cookies[key] = val
                else:
                    self.cookies.pop(key, None)
        res.text = res.body.decode("utf-8", "replace")
        res.location = dict(res.headers).get("Location", "")
        return res

    get = lambda self, path, **kw: self.request("GET", path, **kw)
    post = lambda self, path, form=None, **kw: self.request("POST", path, form, **kw)


class WebCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.svc = ClubService(self.dir)
        s = self.svc
        s.menu.create({"id": "D001", "name": "Mojito", "category": "Cocktails", "price": 200,
                       "stock": 20, "low_stock_level": 2, "available": "on"})
        s.tables.create({"id": "T01", "seats": 4, "zone": "Poolside"})
        s.staff.create({"id": "CSH01", "role": "Cashier", "name": "Cash Ier", "pin": "1234", "on_duty": "on"})
        s.staff.create({"id": "SRV01", "role": "Server", "name": "Ser Ver", "pin": "1111", "on_duty": "on"})
        s.staff.create({"id": "OWN01", "role": "Owner", "name": "The Owner", "pin": "correct-horse-9"})
        self.app = WebApp(s)
        self.guest, self.cashier, self.owner = Browser(self.app), Browser(self.app), Browser(self.app)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def place(self, method="Cash", client=None):
        res = (client or self.guest).post("/order", {
            "table_id": "T01", "server_id": "ANY", "customer_name": "Guest+One",
            "qty_D001": "2", "payment_method": method})
        self.assertEqual(res.status, 303, res.text[:300])
        return res.location

    def sign_in_owner(self):
        res = self.owner.post("/owner/login", {"staff_id": "OWN01", "pin": "correct-horse-9"})
        self.assertEqual(res.status, 303)

    def sign_in_cashier(self):
        self.assertEqual(self.cashier.post("/staff/login", {"staff_id": "CSH01", "pin": "1234"}).status, 303)


class GuestPages(WebCase):
    def test_guest_pages_and_mobile_files(self):
        for path in ("/", "/order", "/track", "/history", "/staff/login", "/healthz",
                     "/manifest.webmanifest", "/sw.js", "/offline", "/static/app.js", "/static/icon-192.png"):
            self.assertEqual(self.guest.get(path).status, 200, path)
        page = self.guest.get("/order").text
        self.assertIn('name="viewport"', page)
        self.assertIn('rel="manifest"', page)
        self.assertNotIn("<script>", page)                      # CSP: scripts only from files

    def test_order_flow_gives_tracking_code(self):
        where = self.place()
        self.assertRegex(where, r"^/track/O001\?k=[0-9a-f]{8}&new=1$")
        page = self.guest.get(where).text
        self.assertIn("Order code", page)
        self.assertIn("Order placed", page)                      # history timeline
        self.assertIn('id="save-order"', page)                   # saved on the phone

    def test_online_order_goes_to_pay_page_with_code(self):
        where = self.place("Online")
        self.assertRegex(where, r"^/pay/O001\?k=[0-9a-f]{8}$")
        self.assertEqual(self.guest.get(where).status, 200)
        paid = self.guest.post(where, {"channel": "GCash", "account": "09171234567"})
        self.assertEqual(paid.status, 303)

    def test_tracking_needs_the_code(self):
        self.place()
        self.assertEqual(self.guest.get("/track/O001").status, 404)
        self.assertEqual(self.guest.get("/track/O001?k=deadbeef").status, 404)
        self.assertEqual(self.guest.get("/pay/O001?k=deadbeef").status, 404)
        key = self.svc.track_key("O001")
        self.assertEqual(self.guest.get(f"/track?id=O001&code={key}").status, 303)
        self.assertEqual(self.guest.get("/track?id=O001&code=wrong").status, 404)

    def test_history_api(self):
        self.place()
        key = self.svc.track_key("O001")
        data = json.loads(self.guest.get(f"/api/status?o=O001.{key},O001.bad,O777.x").text)
        self.assertEqual([c["id"] for c in data], ["O001"])
        self.assertEqual(data[0]["status"], "Pending")


class Security(WebCase):
    def test_security_headers(self):
        res = self.guest.get("/")
        headers = dict(res.headers)
        for name in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
            self.assertIn(name, headers)
        self.assertNotIn("Strict-Transport-Security", headers)
        secure = Browser(WebApp(self.svc, secure=True)).get("/")
        self.assertIn("Strict-Transport-Security", dict(secure.headers))

    def test_cross_site_post_is_blocked(self):
        res = self.guest.post("/order", {"table_id": "T01"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(res.status, 403)
        self.assertEqual(self.svc.orders.count(), 0)

    def test_login_lockout_after_five_failures(self):
        for _ in range(5):
            self.assertEqual(self.cashier.post("/staff/login", {"staff_id": "CSH01", "pin": "0000"}).status, 401)
        locked = self.cashier.post("/staff/login", {"staff_id": "CSH01", "pin": "1234"})
        self.assertEqual(locked.status, 401)
        self.assertIn("Too many", locked.text)

    def test_session_cookie_flags(self):
        res = self.cashier.post("/staff/login", {"staff_id": "CSH01", "pin": "1234"})
        cookie = dict(res.headers)["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite", cookie)
        res = Browser(WebApp(self.svc, secure=True)).post("/staff/login", {"staff_id": "CSH01", "pin": "1234"})
        self.assertIn("Secure", dict(res.headers)["Set-Cookie"])

    def test_idle_sessions_expire(self):
        self.sign_in_cashier()
        self.assertEqual(self.cashier.get("/cashier").status, 200)
        for data in self.app.sessions.values():
            data["last"] -= web.IDLE_LIMIT["staff"] + 5
        self.assertEqual(self.cashier.get("/cashier").status, 303)

    def test_owner_idle_timeout_is_shorter(self):
        self.sign_in_owner()
        for data in self.app.sessions.values():
            data["last"] -= web.IDLE_LIMIT["owner"] + 5
        self.assertEqual(self.owner.get("/owner").location.split("?")[0], "/owner/login")

    def test_wrong_door_is_refused_with_the_generic_error(self):
        res = self.cashier.post("/staff/login", {"staff_id": "OWN01", "pin": "correct-horse-9"})
        self.assertEqual(res.status, 401)
        self.assertIn("Wrong staff ID or PIN", res.text)
        res = self.owner.post("/owner/login", {"staff_id": "CSH01", "pin": "1234"})
        self.assertEqual(res.status, 401)

    def test_staff_session_does_not_open_owner_site(self):
        self.sign_in_cashier()
        res = self.cashier.get("/owner")
        self.assertEqual(res.status, 303)
        self.assertTrue(res.location.startswith("/owner/login"))
        self.assertEqual(self.cashier.post("/owner/orders/O001/void", {"reason": "nope nope"}).status, 303)

    def test_owner_session_does_not_open_cashier_pages(self):
        self.sign_in_owner()
        self.owner.cookies["pk_staff"] = self.owner.cookies["pk_owner"]     # replay token as staff cookie
        self.assertEqual(self.owner.get("/cashier").status, 303)

    def test_html_is_escaped(self):
        self.guest.post("/order", {"table_id": "T01", "server_id": "ANY", "customer_name": "%3Cscript%3Ex%3C%2Fscript%3E",
                                   "qty_D001": "1", "payment_method": "Cash"})
        self.sign_in_cashier()
        page = self.cashier.get("/orders").text
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)


class OwnerSite(WebCase):
    def test_owner_flow_accept_void_and_sales(self):
        self.place()
        self.sign_in_owner()
        dash = self.owner.get("/owner")
        self.assertEqual(dash.status, 200)
        self.assertIn("Orders to accept", dash.text)
        self.assertIn("Accept order", dash.text)
        self.assertEqual(self.owner.post("/owner/orders/O001/status", {"status": "Confirmed"}).status, 303)
        self.assertEqual(self.svc.orders.get("O001").status, "Confirmed")
        self.assertEqual(self.owner.post("/owner/orders/O001/cash", {}).status, 303)
        self.assertTrue(self.svc.orders.get("O001").paid)
        today = self.owner.get("/owner/today")
        self.assertIn("₱400.00", today.text)
        confirm = self.owner.get("/owner/orders/O001/void")
        self.assertEqual(confirm.status, 200)
        self.assertIn("refund due", confirm.text)
        bad = self.owner.post("/owner/orders/O001/void", {"reason": ""})
        self.assertEqual(bad.status, 400)
        ok = self.owner.post("/owner/orders/O001/void", {"reason": "guest+left"})
        self.assertEqual(ok.status, 303)
        self.assertEqual(self.svc.orders.get("O001").status, "Voided")
        self.assertIn("₱0.00", self.owner.get("/owner/today").text)
        sales = self.owner.get("/owner/sales")
        self.assertEqual(sales.status, 200)
        self.assertIn("guest left", sales.text)
        self.assertEqual(self.owner.get("/owner/sales?period=2026-99").status, 303)
        csv = self.owner.get("/owner/sales/export?period=all")
        self.assertEqual(csv.status, 200)
        self.assertIn("text/csv", csv.content_type)

    def test_owner_sees_history_and_menu(self):
        self.place()
        self.sign_in_owner()
        page = self.owner.get("/owner/orders/O001").text
        self.assertIn("Order placed", page)
        self.assertEqual(self.owner.get("/owner/orders?q=Guest&date=").status, 200)
        self.assertIn("Mojito", self.owner.get("/owner/menu").text)
        self.owner.post("/owner/menu/D001/availability", {"available": ""})
        self.assertFalse(self.svc.menu.get("D001").available)
        self.owner.post("/owner/menu/D001/restock", {"quantity": "5"})
        self.assertEqual(self.svc.menu.get("D001").stock, 23)    # 20 - 2 ordered + 5 restocked

    def test_cashier_has_no_void_button_or_route(self):
        self.place()
        self.sign_in_cashier()
        self.assertNotIn("/void", self.cashier.get("/orders/O001").text)
        self.assertNotIn("Voided", self.cashier.get("/manage/staff").text)
        res = self.cashier.post("/orders/O001/status", {"status": "Voided"})
        self.assertIn("err=", res.location)                     # refused with a message
        self.assertEqual(self.svc.orders.get("O001").status, "Pending")

    def test_cashier_cannot_edit_owner_through_staff_pages(self):
        self.sign_in_cashier()
        self.assertEqual(self.cashier.get("/manage/staff/OWN01/edit").status, 403)
        self.assertEqual(self.cashier.post("/manage/staff/OWN01/edit", {"name": "X+X", "pin": "hijacked-123"}).status, 403)
        self.assertEqual(self.cashier.post("/manage/staff/new", {"id": "OWN09", "role": "Owner", "name": "Sneaky",
                                                                  "pin": "sneaky-pass-1"}).status, 403)

    def test_voided_status_visible_to_guest(self):
        where = self.place()
        self.sign_in_owner()
        self.owner.post("/owner/orders/O001/void", {"reason": "kitchen+closed"})
        page = self.guest.get(where).text
        self.assertIn("voided", page.lower())
        self.assertIn("kitchen closed", page)


class SplitDeployment(WebCase):
    """Public site and private owner site on two real ports."""

    def start(self, scope):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(WebApp(self.svc, scope)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        self.addCleanup(httpd.server_close)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    @staticmethod
    def status(url):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        try:
            return opener.open(url, timeout=5).status
        except urllib.error.HTTPError as error:
            return error.code

    def test_public_port_does_not_know_the_owner_site(self):
        public = self.start("public")
        self.assertEqual(self.status(public + "/"), 200)
        self.assertEqual(self.status(public + "/owner/login"), 404)
        self.assertEqual(self.status(public + "/owner"), 404)
        self.assertEqual(self.status(public + "/owner/sales"), 404)

    def test_private_port_serves_only_the_owner_site(self):
        private = self.start("private")
        self.assertEqual(self.status(private + "/owner/login"), 200)
        self.assertEqual(self.status(private + "/order"), 404)
        self.assertEqual(self.status(private + "/staff/login"), 404)
        self.assertEqual(self.status(private + "/healthz"), 200)
        self.assertEqual(self.status(private + "/"), 303)

    def test_big_request_is_refused(self):
        public = self.start("public")
        req = urllib.request.Request(public + "/order", data=b"x" * 1_100_000, method="POST")
        with self.assertRaises((urllib.error.HTTPError, ConnectionError, urllib.error.URLError)):
            urllib.request.urlopen(req, timeout=5)


if __name__ == "__main__":
    unittest.main()
