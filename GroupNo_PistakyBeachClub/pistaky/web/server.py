"""The website: a small router on top of Python's built-in http.server.

Every route calls ``ClubService`` and returns a page from ``views``. Expected
errors (``ClubError``) become friendly messages; anything unexpected becomes a
500 page and is logged, so bad input can never crash the server.
"""

import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from ..exceptions import (AuthenticationError, ClubError, PermissionDeniedError,
                          RecordNotFoundError)
from . import views
from .entities import ENTITIES, form_values

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_BODY = 1_000_000
ROUTES = []
log = logging.getLogger("pistaky")

STAFF_COOKIE, OWNER_COOKIE = "pk_staff", "pk_owner"
IDLE_LIMIT = {"staff": 8 * 3600, "owner": 60 * 60}    # seconds without activity
ABSOLUTE_LIMIT = 12 * 3600                            # always sign in again after this
MAX_TRIES, LOCK_SECONDS = 5, 300                      # login lockout
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' "
       "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "form-action 'self'; base-uri 'self'")


class Request:
    """Everything a handler needs to know about one HTTP request."""

    def __init__(self, method, path, query, form, actor, ip=""):
        self.method, self.path, self.query, self.form, self.actor = method, path, query, form, actor
        self.ip = ip
        self.params = ()
        self.ok = query.get("ok", "")
        self.err = query.get("err", "")


class Response:
    def __init__(self, body="", status=200, content_type="text/html; charset=utf-8",
                 headers=None):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.content_type = content_type
        self.headers = list(headers or [])


def redirect(location, ok="", err="", headers=None):
    params = {k: v for k, v in (("ok", ok), ("err", err)) if v}
    if params:
        location += ("&" if "?" in location else "?") + urlencode(params)
    return Response("", 303, headers=[("Location", location)] + list(headers or []))


def safe_path(value, default):
    """Only allow redirects back to a path on this site."""
    if value.startswith("/") and not value.startswith("//") and "\n" not in value:
        return value
    return default


def route(method, pattern, scope="public"):
    """scope: 'public' (guests, cashier, server), 'private' (owner site) or
    'shared' (static files, health check). See WebApp.scope."""
    def decorator(func):
        ROUTES.append((method, re.compile(f"^{pattern}$"), func, scope))
        return func
    return decorator


def make_cookie(name, value, secure, strict=False, max_age=None):
    parts = [f"{name}={value}", "Path=/", "HttpOnly", f"SameSite={'Strict' if strict else 'Lax'}"]
    if secure:
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return "; ".join(parts)


ENTITY = "(" + "|".join(ENTITIES) + ")"
ID = "([A-Za-z0-9-]+)"


class WebApp:
    """Routes and handlers. One instance serves all requests."""

    def __init__(self, service, scope="all", secure=False, trust_proxy=False):
        """scope 'all' serves everything on one port; 'public' hides the owner
        site; 'private' serves ONLY the owner site (run it on a private port,
        a separate sub-domain or behind a VPN)."""
        self.service = service
        self.scope = scope
        self.secure = secure
        self.trust_proxy = trust_proxy
        self.sessions = {}
        self.failures = {}
        self.sessions_lock = threading.Lock()

    # ----- sessions ---------------------------------------------------------
    @staticmethod
    def kind_for(path):
        return "owner" if path == "/owner" or path.startswith("/owner/") else "staff"

    def start_session(self, staff_id, kind):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.sessions_lock:
            self.sessions = {t: v for t, v in self.sessions.items()
                             if now - v["last"] < IDLE_LIMIT[v["kind"]] and now - v["born"] < ABSOLUTE_LIMIT}
            self.sessions[token] = {"id": staff_id, "kind": kind, "born": now, "last": now}
        return token

    def end_session(self, cookie_header, kind):
        token = self.__cookie(cookie_header, OWNER_COOKIE if kind == "owner" else STAFF_COOKIE)
        with self.sessions_lock:
            self.sessions.pop(token, None)

    @staticmethod
    def __cookie(cookie_header, name):
        cookies = SimpleCookie()
        try:
            cookies.load(cookie_header or "")
        except Exception:
            return ""
        morsel = cookies.get(name)
        return morsel.value if morsel else ""

    def actor_for(self, cookie_header, kind="staff"):
        token = self.__cookie(cookie_header, OWNER_COOKIE if kind == "owner" else STAFF_COOKIE)
        now = time.time()
        with self.sessions_lock:
            data = self.sessions.get(token)
            if data and (data["kind"] != kind or now - data["last"] > IDLE_LIMIT[kind]
                         or now - data["born"] > ABSOLUTE_LIMIT):
                self.sessions.pop(token, None)
                data = None
            if data:
                data["last"] = now
        if not data or not self.service.staff.exists(data["id"]):
            return None
        staff = self.service.staff.get(data["id"])
        return staff if (staff.role == "Owner") == (kind == "owner") else None

    # ----- login protection -------------------------------------------------
    def check_lock(self, ip, staff_id):
        entry = self.failures.get((ip, staff_id.upper()))
        if entry and entry[1] > time.time():
            minutes = int((entry[1] - time.time()) // 60) + 1
            raise AuthenticationError(f"Too many wrong attempts. Try again in about {minutes} minute(s).")

    def record_failure(self, ip, staff_id):
        key = (ip, staff_id.upper())
        count, locked = self.failures.get(key, (0, 0))
        count += 1
        if count >= MAX_TRIES:
            count, locked = 0, time.time() + LOCK_SECONDS
        self.failures[key] = (count, locked)
        if len(self.failures) > 5000:
            self.failures.clear()

    def clear_failures(self, ip, staff_id):
        self.failures.pop((ip, staff_id.upper()), None)

    # ----- request safety ---------------------------------------------------
    def same_origin(self, headers):
        """CSRF defence for POST: browsers always send Origin (or Referer);
        it must match this site. Together with SameSite cookies."""
        origin = headers.get("Origin") or ""
        if not origin and headers.get("Referer"):
            origin = headers["Referer"]
        if not origin:
            return True                      # not a browser form (curl, tests)
        host = (headers.get("X-Forwarded-Host") if self.trust_proxy else "") or headers.get("Host", "")
        return urlsplit(origin).netloc.lower() == host.lower()

    # ----- plumbing ---------------------------------------------------------
    def handle(self, method, raw_path, body, cookie_header, headers=None, ip=""):
        headers = headers or {}
        split = urlsplit(raw_path)
        query = {k: v[0] for k, v in parse_qs(split.query).items()}
        form = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
        kind = self.kind_for(split.path)
        if method == "POST" and not self.same_origin(headers):
            return self.finish(Response(
                "<h1>Blocked</h1><p>This request did not come from this site.</p>", 403))
        with self.service.lock:
            req = Request(method, split.path, query, form, self.actor_for(cookie_header, kind), ip)
            req.cookie_header = cookie_header
            try:
                for route_method, pattern, func, scope in ROUTES:
                    match = pattern.match(split.path)
                    if route_method == method and match and (
                            self.scope == "all" or scope in ("shared", self.scope)):
                        req.params = match.groups()
                        return self.finish(func(self, req))
                return self.finish(self.page(req, views.message_page(
                    req, "Page not found", "That page does not exist."), 404))
            except PermissionDeniedError as error:
                if req.actor is None:
                    login = "/owner/login" if kind == "owner" else "/staff/login"
                    return self.finish(redirect(login, err=str(error)))
                return self.finish(self.page(req, views.message_page(req, "Not allowed", str(error)), 403))
            except RecordNotFoundError as error:
                return self.finish(self.page(req, views.message_page(req, "Not found", str(error)), 404))
            except ClubError as error:
                return self.finish(self.page(req, views.message_page(req, "Something went wrong", str(error)), 400))
            except Exception:                      # never let the server crash
                log.exception("Unexpected error on %s %s", method, raw_path)
                return self.finish(self.page(req, views.message_page(
                    req, "Server error", "Something unexpected happened. Please try again."), 500))

    @staticmethod
    def page(req, html, status=200):
        return Response(html, status)

    def finish(self, response):
        names = {name.lower() for name, _ in response.headers}
        extra = [("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                 ("Referrer-Policy", "same-origin"), ("Content-Security-Policy", CSP),
                 ("Permissions-Policy", "camera=(), microphone=(), geolocation=()")]
        if "cache-control" not in names:
            extra.append(("Cache-Control", "no-store"))
        if self.secure:
            extra.append(("Strict-Transport-Security", "max-age=31536000; includeSubDomains"))
        response.headers += extra
        return response

    # ----- static + public pages -------------------------------------------
    @staticmethod
    def static_response(name, cache="public, max-age=3600", content_type=None, headers=None):
        path = os.path.realpath(os.path.join(STATIC_DIR, name))
        if not path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(path):
            raise RecordNotFoundError("File not found.")
        with open(path, "rb") as handle:
            data = handle.read()
        kind = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        return Response(data, content_type=kind, headers=[("Cache-Control", cache)] + list(headers or []))

    @route("GET", "/static/(.+)", scope="shared")
    def static_file(self, req):
        return self.static_response(req.params[0])

    @route("GET", "/sw.js", scope="shared")
    def service_worker(self, req):
        return self.static_response("sw.js", "no-cache", "text/javascript; charset=utf-8",
                                    [("Service-Worker-Allowed", "/")])

    @route("GET", "/manifest.webmanifest", scope="public")
    def manifest(self, req):
        return self.static_response("manifest.webmanifest", content_type="application/manifest+json")

    @route("GET", "/owner/manifest.webmanifest", scope="private")
    def owner_manifest(self, req):
        return self.static_response("owner.webmanifest", content_type="application/manifest+json")

    @route("GET", "/offline", scope="shared")
    def offline(self, req):
        return self.page(req, views.message_page(
            req, "You are offline", "Check your signal and try again. Your order history is saved on this phone."))

    @route("GET", "/robots.txt", scope="shared")
    def robots(self, req):
        return Response("User-agent: *\nDisallow: /owner\nDisallow: /staff\nDisallow: /cashier\n"
                        "Disallow: /server\nDisallow: /track\nDisallow: /pay\n", content_type="text/plain")

    @route("GET", "/healthz", scope="shared")
    def health(self, req):
        """Used by hosting platforms to check the site is alive."""
        counts = {"menu": self.service.menu.count(), "orders": self.service.orders.count()}
        return Response(json.dumps({"status": "ok", **counts}), content_type="application/json")

    @route("GET", "/")
    def home(self, req):
        return self.page(req, views.home(req, self.service))

    @route("GET", "/order")
    def order_form(self, req):
        return self.page(req, views.order_form(req, self.service))

    @route("POST", "/order")
    def order_submit(self, req):
        quantities = {k[4:]: v for k, v in req.form.items() if k.startswith("qty_")}
        method = req.form.get("payment_method", "Cash")
        try:
            order = self.service.place_order(
                req.form.get("table_id", ""), req.form.get("server_id", "ANY"),
                req.form.get("customer_name", ""), quantities, req.form.get("notes", ""),
                payment_method=method)
        except ClubError as error:
            return self.page(req, views.order_form(req, self.service, req.form, str(error)), 400)
        key = self.service.track_key(order.record_id)
        if order.payment_method == "Online":
            return redirect(f"/pay/{order.record_id}?k={key}")
        return redirect(f"/track/{order.record_id}?k={key}&new=1")

    @route("GET", f"/pay/{ID}")
    def pay_form(self, req):
        order = self.service.order_by_key(req.params[0], req.query.get("k"))
        if order.paid or order.payment_method != "Online" or not order.is_open:
            return redirect(f"/track/{order.record_id}?k={self.service.track_key(order.record_id)}")
        return self.page(req, views.pay_page(req, self.service, order))

    @route("POST", f"/pay/{ID}")
    def pay_submit(self, req):
        order = self.service.order_by_key(req.params[0], req.query.get("k"))
        try:
            self.service.pay_online(order.record_id, req.form.get("channel", ""),
                                    req.form.get("account", ""))
        except ClubError as error:
            return self.page(req, views.pay_page(req, self.service, order, req.form, str(error)), 400)
        key = self.service.track_key(order.record_id)
        return redirect(f"/track/{order.record_id}?k={key}&new=1", ok="Payment received. Thank you!")

    @route("GET", "/track")
    def track_lookup(self, req):
        if req.query.get("id"):
            try:
                order = self.service.order_by_key(req.query["id"], req.query.get("code"))
            except RecordNotFoundError as error:
                return self.page(req, views.track_lookup(req, str(error)), 404)
            return redirect(f"/track/{order.record_id}?k={self.service.track_key(order.record_id)}")
        return self.page(req, views.track_lookup(req))

    @route("GET", f"/track/{ID}")
    def track_order(self, req):
        try:
            order = self.service.order_by_key(req.params[0], req.query.get("k"))
        except RecordNotFoundError as error:
            return self.page(req, views.track_lookup(req, str(error)), 404)
        return self.page(req, views.track_page(req, self.service, order, "new" in req.query))

    @route("GET", "/history")
    def history(self, req):
        """The guest's own orders. The list lives on the guest's phone (their
        browser); the server only answers for order numbers + codes it is given."""
        return self.page(req, views.history_page(req))

    @route("GET", "/api/status")
    def api_status(self, req):
        tokens = [t for t in req.query.get("o", "").split(",") if t]
        data = self.service.public_status(tokens)
        return Response(json.dumps(data), content_type="application/json")

    # ----- sign in / out ----------------------------------------------------
    @route("GET", "/staff/login")
    def login_form(self, req):
        return self.page(req, views.login_page(req))

    def sign_in(self, req, kind):
        """Shared by the staff and owner sign-in. Returns (staff, error)."""
        staff_id = req.form.get("staff_id", "").strip()
        try:
            self.check_lock(req.ip, staff_id)
            staff = self.service.login(staff_id, req.form.get("pin", ""))
            if (staff.role == "Owner") != (kind == "owner"):      # wrong door: same generic error
                raise AuthenticationError("Wrong staff ID or PIN.")
        except AuthenticationError as error:
            self.record_failure(req.ip, staff_id)
            log.warning("Failed %s sign-in for %r from %s", kind, staff_id, req.ip)
            return None, str(error)
        self.clear_failures(req.ip, staff_id)
        return staff, ""

    @route("POST", "/staff/login")
    def login(self, req):
        staff, error = self.sign_in(req, "staff")
        if error:
            return self.page(req, views.login_page(req, error, req.form.get("staff_id", "")), 401)
        token = self.start_session(staff.record_id, "staff")
        cookie = make_cookie(STAFF_COOKIE, token, self.secure)
        return redirect("/staff", headers=[("Set-Cookie", cookie)])

    @route("POST", "/staff/logout")
    def logout(self, req):
        self.end_session(req.cookie_header, "staff")
        cookie = make_cookie(STAFF_COOKIE, "", self.secure, max_age=0)
        return redirect("/", ok="You are signed out.", headers=[("Set-Cookie", cookie)])

    @route("GET", "/staff")
    def staff_home(self, req):
        if req.actor is None:
            raise PermissionDeniedError("Please sign in first.")
        return redirect("/cashier" if req.actor.can("orders.view_all") else "/server")

    # ----- OWNER SITE (private) ---------------------------------------------
    # Everything below is registered with scope="private": on a split
    # deployment these pages exist only on the private port / sub-domain.
    @route("GET", "/", scope="private")
    def private_root(self, req):
        return redirect("/owner")

    @route("GET", "/owner/login", scope="private")
    def owner_login_form(self, req):
        if req.actor:
            return redirect("/owner")
        return self.page(req, views.owner_login_page(req, self.service))

    @route("POST", "/owner/login", scope="private")
    def owner_login(self, req):
        staff, error = self.sign_in(req, "owner")
        if error:
            return self.page(req, views.owner_login_page(req, self.service, error, req.form.get("staff_id", "")), 401)
        token = self.start_session(staff.record_id, "owner")
        cookie = make_cookie(OWNER_COOKIE, token, self.secure, strict=True)
        return redirect("/owner", headers=[("Set-Cookie", cookie)])

    @route("POST", "/owner/logout", scope="private")
    def owner_logout(self, req):
        self.end_session(req.cookie_header, "owner")
        cookie = make_cookie(OWNER_COOKIE, "", self.secure, strict=True, max_age=0)
        return redirect("/owner/login", ok="You are signed out.", headers=[("Set-Cookie", cookie)])

    @route("GET", "/owner", scope="private")
    def owner_dashboard(self, req):
        self.service.require(req.actor, "owner.site")
        return self.page(req, views.owner_dashboard(req, self.service, self.service.dashboard(req.actor)))

    @route("GET", "/owner/orders", scope="private")
    def owner_orders(self, req):
        self.service.require(req.actor, "owner.site")
        f = {k: req.query.get(k, "") for k in ("q", "status", "payment", "date")}
        found = self.service.orders_for(req.actor, f["q"], f["status"], "", f["payment"], f["date"])
        return self.page(req, views.owner_orders_page(req, self.service, found, f))

    @route("GET", f"/owner/orders/{ID}", scope="private")
    def owner_order(self, req):
        self.service.require(req.actor, "owner.site")
        order = self.service.order_for(req.actor, req.params[0])
        return self.page(req, views.owner_order_page(req, self.service, order))

    def owner_action(self, req, order_id, action, ok):
        """Run a service call, then come back to the order with a message."""
        self.service.require(req.actor, "owner.site")
        back = safe_path(req.form.get("return_to", ""), f"/owner/orders/{order_id}")
        try:
            action()
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect(back, err=str(error))
        return redirect(back, ok=ok)

    @route("POST", f"/owner/orders/{ID}/status", scope="private")
    def owner_status(self, req):
        order_id = req.params[0]
        return self.owner_action(
            req, order_id,
            lambda: self.service.set_order_status(req.actor, order_id, req.form.get("status", "")),
            f"Order {order_id.upper()} updated.")

    @route("POST", f"/owner/orders/{ID}/cash", scope="private")
    def owner_cash(self, req):
        order_id = req.params[0]
        return self.owner_action(req, order_id, lambda: self.service.receive_cash(req.actor, order_id),
                                 "Cash payment recorded.")

    @route("GET", f"/owner/orders/{ID}/void", scope="private")
    def owner_void_form(self, req):
        self.service.require(req.actor, "orders.void")
        order = self.service.order_for(req.actor, req.params[0])
        return self.page(req, views.owner_void_page(req, self.service, order))

    @route("POST", f"/owner/orders/{ID}/void", scope="private")
    def owner_void(self, req):
        order_id = req.params[0]
        self.service.require(req.actor, "orders.void")
        try:
            self.service.void_order(req.actor, order_id, req.form.get("reason", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            order = self.service.order_for(req.actor, order_id)
            return self.page(req, views.owner_void_page(req, self.service, order, req.form, str(error)), 400)
        return redirect(f"/owner/orders/{order_id}", ok=f"Order {order_id.upper()} voided.")

    @route("GET", "/owner/menu", scope="private")
    def owner_menu(self, req):
        self.service.require(req.actor, "owner.site")
        return self.page(req, views.owner_menu_page(req, self.service))

    @route("POST", f"/owner/menu/{ID}/availability", scope="private")
    def owner_availability(self, req):
        self.service.require(req.actor, "owner.site")
        try:
            item = self.service.update_record(req.actor, "menu", req.params[0],
                                              {"available": req.form.get("available", "")})
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/owner/menu", err=str(error))
        return redirect("/owner/menu", ok=f"{item.name} is now {'available' if item.available else 'hidden from ordering'}.")

    @route("POST", f"/owner/menu/{ID}/restock", scope="private")
    def owner_restock(self, req):
        self.service.require(req.actor, "owner.site")
        try:
            item = self.service.restock(req.actor, req.params[0], req.form.get("quantity", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/owner/menu", err=str(error))
        return redirect("/owner/menu", ok=f"{item.name} now has {item.stock} in stock.")

    @route("GET", "/owner/today", scope="private")
    def owner_today(self, req):
        self.service.require(req.actor, "owner.site")
        today = views.datetime.now().strftime("%Y-%m-%d")
        return self.page(req, views.owner_today_page(req, self.service, self.service.sales_report(req.actor, today)))

    @route("GET", "/owner/sales", scope="private")
    def owner_sales(self, req):
        self.service.require(req.actor, "owner.site")
        period = req.query.get("period", "all") or "all"
        try:
            report = self.service.sales_report(req.actor, period)
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/owner/sales", err=str(error))
        return self.page(req, views.owner_sales_page(req, report, period))

    @route("GET", "/owner/sales/export", scope="private")
    def owner_export(self, req):
        self.service.require(req.actor, "owner.site")
        try:
            path = self.service.export_sales_csv(req.actor, req.query.get("period", "all"))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/owner/sales", err=str(error))
        with open(path, "rb") as handle:
            data = handle.read()
        return Response(data, content_type="text/csv; charset=utf-8",
                        headers=[("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')])

    # ----- server (floor) ---------------------------------------------------
    @route("GET", "/server")
    def server_orders(self, req):
        self.service.require(req.actor, "orders.view_own")
        return self.page(req, views.server_page(req, self.service, self.service.orders_for(req.actor)))

    # ----- cashier: dashboard + orders -------------------------------------
    @route("GET", "/cashier")
    def cashier(self, req):
        return self.page(req, views.cashier_dashboard(req, self.service, self.service.dashboard(req.actor)))

    @route("GET", "/orders")
    def orders(self, req):
        self.service.require(req.actor, "orders.view_all")
        keyword, status, source, payment = (req.query.get(k, "") for k in ("q", "status", "source", "payment"))
        found = self.service.orders_for(req.actor, keyword, status, source, payment)
        return self.page(req, views.orders_page(req, self.service, found, keyword, status, source, payment))

    @route("GET", "/orders/new")
    def walk_in_form(self, req):
        self.service.require(req.actor, "orders.create")
        return self.page(req, views.order_form(req, self.service, walk_in=True))

    @route("POST", "/orders/new")
    def walk_in_submit(self, req):
        self.service.require(req.actor, "orders.create")
        quantities = {k[4:]: v for k, v in req.form.items() if k.startswith("qty_")}
        try:
            order = self.service.place_order(
                req.form.get("table_id", ""), req.form.get("server_id", "ANY"),
                req.form.get("customer_name", ""), quantities, req.form.get("notes", ""), "walk-in")
        except ClubError as error:
            return self.page(req, views.order_form(req, self.service, req.form, str(error), True), 400)
        return redirect(f"/orders/{order.record_id}", ok=f"Order {order.record_id} created.")

    @route("GET", f"/orders/{ID}")
    def order_detail(self, req):
        order = self.service.order_for(req.actor, req.params[0])
        return self.page(req, views.order_detail(req, self.service, order))

    @route("POST", f"/orders/{ID}/status")
    def order_status(self, req):
        order_id, back = req.params[0], safe_path(req.form.get("return_to", ""), "/orders")
        try:
            self.service.set_order_status(req.actor, order_id, req.form.get("status", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect(back, err=str(error))
        return redirect(back, ok=f"Order {order_id.upper()} updated.")

    @route("POST", f"/orders/{ID}/assign")
    def order_assign(self, req):
        order_id = req.params[0]
        try:
            self.service.assign_server(req.actor, order_id, req.form.get("server_id", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect(f"/orders/{order_id}", err=str(error))
        return redirect(f"/orders/{order_id}", ok="Server reassigned.")

    @route("POST", f"/orders/{ID}/cash")
    def order_cash(self, req):
        order_id = req.params[0]
        try:
            self.service.receive_cash(req.actor, order_id)
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect(f"/orders/{order_id}", err=str(error))
        return redirect(f"/orders/{order_id}", ok="Cash payment recorded.")

    @route("POST", f"/orders/{ID}/edit")
    def order_edit(self, req):
        order_id = req.params[0]
        try:
            self.service.edit_order(req.actor, order_id, req.form.get("customer_name", ""),
                                    req.form.get("table_id", ""), req.form.get("notes", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            order = self.service.order_for(req.actor, order_id)
            return self.page(req, views.order_detail(req, self.service, order, req.form, str(error)), 400)
        return redirect(f"/orders/{order_id}", ok="Order details saved.")

    @route("GET", f"/orders/{ID}/delete")
    def order_delete_confirm(self, req):
        order = self.service.order_for(req.actor, req.params[0])
        self.service.require(req.actor, "orders.manage")
        return self.page(req, views.confirm_delete(
            req, f"Order {order.record_id} for {order.customer_name} ({views.peso(order.total)})",
            f"/orders/{order.record_id}/delete", f"/orders/{order.record_id}"))

    @route("POST", f"/orders/{ID}/delete")
    def order_delete(self, req):
        self.service.delete_order(req.actor, req.params[0])
        return redirect("/orders", ok="Order deleted.")

    # ----- cashier: generic management pages -------------------------------
    @route("GET", f"/manage/{ENTITY}")
    def manage_list(self, req):
        entity, keyword = req.params[0], req.query.get("q", "")
        records = self.service.list_records(req.actor, entity, keyword)
        return self.page(req, views.manage_list(req, self.service, entity, records, keyword))

    @route("GET", f"/manage/{ENTITY}/new")
    def manage_new(self, req):
        entity = req.params[0]
        self.service.require(req.actor, "orders.view_all")
        self.service.list_records(req.actor, entity)       # permission check
        return self.page(req, views.manage_form(req, self.service, entity, "create"))

    @route("POST", f"/manage/{ENTITY}/new")
    def manage_create(self, req):
        entity = req.params[0]
        values = form_values(entity, req.form, "create")
        try:
            record = self.service.create_record(req.actor, entity, values)
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return self.page(req, views.manage_form(req, self.service, entity, "create", None, values, str(error)), 400)
        return redirect(f"/manage/{entity}", ok=f"Added {record.record_id}.")

    @route("GET", f"/manage/{ENTITY}/{ID}/edit")
    def manage_edit_form(self, req):
        entity, record_id = req.params
        record = self.service.get_record(req.actor, entity, record_id)
        return self.page(req, views.manage_form(req, self.service, entity, "edit", record))

    @route("POST", f"/manage/{ENTITY}/{ID}/edit")
    def manage_update(self, req):
        entity, record_id = req.params
        values = form_values(entity, req.form, "edit")
        try:
            self.service.update_record(req.actor, entity, record_id, values)
        except PermissionDeniedError:
            raise
        except RecordNotFoundError:
            raise
        except ClubError as error:
            record = self.service.get_record(req.actor, entity, record_id)
            return self.page(req, views.manage_form(req, self.service, entity, "edit", record, values, str(error)), 400)
        return redirect(f"/manage/{entity}", ok=f"Saved {record_id.upper()}.")

    @route("GET", f"/manage/{ENTITY}/{ID}/delete")
    def manage_delete_confirm(self, req):
        entity, record_id = req.params
        record = self.service.get_record(req.actor, entity, record_id)
        return self.page(req, views.confirm_delete(
            req, f"{record.record_id}: {record.summary()}",
            f"/manage/{entity}/{record.record_id}/delete", f"/manage/{entity}"))

    @route("POST", f"/manage/{ENTITY}/{ID}/delete")
    def manage_delete(self, req):
        entity, record_id = req.params
        try:
            self.service.delete_record(req.actor, entity, record_id)
        except PermissionDeniedError:
            raise
        except RecordNotFoundError:
            raise
        except ClubError as error:
            return redirect(f"/manage/{entity}", err=str(error))
        return redirect(f"/manage/{entity}", ok=f"Deleted {record_id.upper()}.")

    @route("POST", f"/manage/menu/{ID}/restock")
    def restock(self, req):
        try:
            item = self.service.restock(req.actor, req.params[0], req.form.get("quantity", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/manage/menu", err=str(error))
        return redirect("/manage/menu", ok=f"{item.name} now has {item.stock} in stock.")

    @route("POST", f"/manage/staff/{ID}/duty")
    def duty(self, req):
        try:
            staff = self.service.set_duty(req.actor, req.params[0], req.form.get("on_duty", ""))
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/manage/staff", err=str(error))
        state = "on duty" if staff.on_duty else "off duty"
        back = safe_path(req.form.get("return_to", ""), "/manage/staff")
        return redirect(back, ok=f"{staff.name} is now {state}.")

    # ----- cashier: reports --------------------------------------------------
    @route("GET", "/reports")
    def reports(self, req):
        period = req.query.get("period") or views.datetime.now().strftime("%Y-%m-%d")
        try:
            report = self.service.sales_report(req.actor, period)
        except PermissionDeniedError:
            raise
        except ClubError as error:
            fallback = views.datetime.now().strftime("%Y-%m")
            return redirect(f"/reports?period={fallback}", err=str(error))
        return self.page(req, views.reports_page(req, report, period))

    @route("GET", "/reports/export")
    def export(self, req):
        period = req.query.get("period", "")
        try:
            path = self.service.export_sales_csv(req.actor, period)
        except PermissionDeniedError:
            raise
        except ClubError as error:
            return redirect("/reports", err=str(error))
        with open(path, "rb") as handle:
            data = handle.read()
        name = os.path.basename(path)
        return Response(data, content_type="text/csv; charset=utf-8",
                        headers=[("Content-Disposition", f'attachment; filename="{name}"')])


def make_handler(app):
    """Connect http.server to ``WebApp.handle``."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 20                              # drop stalled connections

        def do_GET(self):
            self.respond("GET")

        def do_POST(self):
            self.respond("POST")

        def client_ip(self):
            if app.trust_proxy:
                forwarded = self.headers.get("X-Forwarded-For", "")
                if forwarded:
                    return forwarded.split(",")[-1].strip()
            return self.client_address[0]

        def respond(self, method):
            body = ""
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if length > MAX_BODY:
                    self.send_error(413, "Request too large")
                    return
                body = self.rfile.read(length).decode("utf-8", "replace")
            result = app.handle(method, self.path, body, self.headers.get("Cookie", ""),
                                self.headers, self.client_ip())
            try:
                self.send_response(result.status)
                self.send_header("Content-Type", result.content_type)
                self.send_header("Content-Length", str(len(result.body)))
                for name, value in result.headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(result.body)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass                              # browser closed the tab

        def log_message(self, fmt, *args):
            log.info("%s %s", self.client_ip(), fmt % args)

    return Handler


def run(service, host="127.0.0.1", port=8000, owner_port=None, owner_host=None,
        secure=False, trust_proxy=False):
    """Start the website. With ``owner_port`` the owner site is served ONLY on
    that (private) port and the public port does not know it exists."""
    split = owner_port is not None
    public = ThreadingHTTPServer((host, port), make_handler(
        WebApp(service, "public" if split else "all", secure, trust_proxy)))
    servers = [public]
    print(f"Pistaky Beach Club is running at http://{host}:{port}  (Ctrl+C to stop)")
    if split:
        private_host = owner_host or "127.0.0.1"
        private = ThreadingHTTPServer((private_host, owner_port), make_handler(
            WebApp(service, "private", secure, trust_proxy)))
        servers.append(private)
        threading.Thread(target=private.serve_forever, daemon=True).start()
        print(f"Private OWNER site at http://{private_host}:{owner_port}/owner/login")
    else:
        print(f"Owner site at http://{host}:{port}/owner/login")
    try:
        public.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        for server in servers:
            server.server_close()
