"""HTML pages. Every function receives the request (for the signed-in staff
member and flash messages) and returns a full page as a string. No business
logic lives here - data comes from ``ClubService``."""

from datetime import datetime
from html import escape

from .entities import ENTITIES, MONEY_COLUMNS

STEPS = ("Pending", "Confirmed", "Ready", "Served")
STEP_LABELS = {"Pending": "Received", "Confirmed": "Confirmed",
               "Ready": "Ready at the bar", "Served": "Served to your table"}
NEXT_ACTION = {"Pending": ("Confirmed", "Confirm"),
               "Confirmed": ("Ready", "Mark ready"),
               "Ready": ("Served", "Mark served")}
CHANNELS = (("GCash", "GCash"), ("Maya", "Maya"), ("Card", "Debit / credit card"))

GLASS_SVG = """<svg class="glass" viewBox="0 0 220 300" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4">
<path d="M30 40h160L120 150v100"/><path d="M80 262h60"/><path d="M120 250v12"/>
<path d="M52 72h116" stroke="#c8102e" stroke-width="2.4"/><circle cx="166" cy="42" r="16" stroke="#c8102e"/>
<path d="M158 30l16 24M174 30l-16 24" stroke="#c8102e" opacity=".6"/></svg>"""


def esc(value):
    return escape(str(value), quote=True)


def peso(value):
    return f"₱{value:,.2f}"


def badge(text, extra=""):
    return f'<span class="badge {esc(extra or text)}">{esc(text)}</span>'


def pay_badge(order):
    if order.status == "Voided":
        return badge("Voided · refund due" if order.paid else "Voided", "Voided")
    if order.paid:
        return badge(f"Paid · {order.payment_method}", "paid")
    if order.status == "Cancelled":
        return badge("Cancelled", "Cancelled")
    if order.payment_method == "Online":
        return badge("Awaiting online payment", "unpaid")
    return badge("Cash due", "low")


def server_name(service, server_id):
    return service.staff.get(server_id).name if service.staff.exists(server_id) else server_id


def flash_html(text, kind="err"):
    role = "alert" if kind == "err" else "status"
    return f'<div class="flash {kind}" role="{role}">{esc(text)}</div>' if text else ""


# --------------------------------------------------------------------------
# Page frame
# --------------------------------------------------------------------------
def nav_links(actor):
    if actor is None:
        return [("/", "Home"), ("/order", "Order drinks"), ("/history", "My orders"),
                ("/track", "Track order"), ("/staff/login", "Staff")]
    if actor.role == "Owner":
        return [("/owner", "Dashboard"), ("/owner/orders", "Orders & history"),
                ("/owner/menu", "Menu"), ("/owner/today", "Today's sales"),
                ("/owner/sales", "All sales")]
    if actor.can("orders.view_all"):
        return [("/cashier", "Dashboard"), ("/orders", "Orders"),
                ("/orders/new", "Walk-in"), ("/manage/menu", "Menu"),
                ("/manage/tables", "Tables"), ("/manage/staff", "Staff"),
                ("/reports", "Reports")]
    return [("/server", "My orders")]


def layout(req, title, body, refresh=None, staff_area=False, pending=None):
    links = "".join(
        f'<a href="{href}"{" aria-current=page" if req.path == href else ""}>{esc(label)}</a>'
        for href, label in nav_links(req.actor))
    who = ""
    owner_site = req.path == "/owner" or req.path.startswith("/owner/")
    if req.actor:
        logout = "/owner/logout" if req.actor.role == "Owner" else "/staff/logout"
        who = (f'<div class="who"><span>{esc(req.actor.name)}<small>{esc(req.actor.role)}</small></span>'
               f'<form class="inline" method="post" action="{logout}">'
               '<button class="btn ghost small">Sign out</button></form></div>')
    private = bool(req.actor) or owner_site or req.path.startswith(("/staff", "/cashier", "/server"))
    robots = '<meta name="robots" content="noindex, nofollow">' if private else ""
    manifest = "/owner/manifest.webmanifest" if owner_site else "/manifest.webmanifest"
    pending_attr = f' data-pending="{int(pending)}"' if pending is not None else ""
    brand_href = "/owner" if owner_site and req.actor else "/"
    flash = flash_html(req.ok, "ok") + flash_html(req.err, "err")
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">{meta}{robots}
<meta name="theme-color" content="#070505"><link rel="manifest" href="{manifest}">
<link rel="icon" href="/static/icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/static/icon-192.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<title>{esc(title)} · Pistaky Beach Club</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;1,400&amp;family=Inter:wght@400;500;600&amp;display=swap">
<link rel="stylesheet" href="/static/style.css"></head>
<body class="{'staff' if staff_area or req.actor else 'guest'}"{pending_attr}>
<header class="site-header"><div class="wrap bar">
<a class="brand" href="{brand_href}">Pistaky<span>Beach Club</span></a><nav>{links}</nav>{who}
</div></header>
<main class="wrap">{flash}{body}</main>
<footer><div class="wrap"><span class="brand-small">Pistaky Beach Club</span> Sip now, sway later. Prices are sample estimates. Online payment on this site is a demonstration; no real money moves.</div></footer>
<script src="/static/app.js" defer></script>
</body></html>"""


def table_html(headers, rows, numeric=(), cards=False):
    """``cards=True`` turns each row into a stacked card on phones, so action
    buttons are never hidden off to the side."""
    head = "".join(f'<th class="{"num" if i in numeric else ""}">{esc(h)}</th>'
                   for i, h in enumerate(headers))
    body = "".join(
        "<tr>" + "".join(
            f'<td class="{"num" if i in numeric else ""}" data-label="{esc(headers[i]) if i < len(headers) else ""}">{cell}</td>'
            for i, cell in enumerate(row)) + "</tr>" for row in rows)
    if not rows:
        body = f'<tr><td colspan="{len(headers)}" class="muted">Nothing here yet.</td></tr>'
    return f'<div class="table-wrap{" cards" if cards else ""}"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def post_button(action, label, style="", fields=None):
    hidden = "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
                     for k, v in (fields or {}).items())
    return (f'<form class="inline" method="post" action="{esc(action)}">{hidden}'
            f'<button class="btn small {style}">{esc(label)}</button></form>')


def select_html(name, options, selected="", required=True):
    opts = "".join(
        f'<option value="{esc(v)}"{" selected" if str(v) == str(selected) else ""}>{esc(t)}</option>'
        for v, t in options)
    return f'<select name="{esc(name)}"{" required" if required else ""}>{opts}</select>'


# --------------------------------------------------------------------------
# Guest pages: home, order, pay, track
# --------------------------------------------------------------------------
def home(req, service):
    picks = [i for i in service.menu.orderable() if i.category == "Cocktails"][:3]
    signature = "".join(
        f'<div class="signature"><span class="sig-name">{esc(i.name)}</span>'
        f'<span class="sig-price">{peso(i.price)}</span></div>' for i in picks)
    body = f"""
<section class="hero">
<div class="hero-copy">
<h1 class="wordmark">Pistaky<br><em>Beach Club</em></h1>
<p class="tag">Sip now, sway later.</p>
<p class="lede">Order from your table, pay online or in cash, and your server brings every drink to you.</p>
<div class="actions"><a class="btn" href="/order">Order drinks</a><a class="btn ghost" href="/track">Track my order</a></div>
</div>
<div class="hero-art">{GLASS_SVG}</div>
</section>
<section class="section"><h2>From your table to your glass</h2>
<ol class="steps">
<li><h3>Choose your table and server</h3><p>Pick where you are seated and who looks after you.</p></li>
<li><h3>Pay your way</h3><p>Settle online with GCash, Maya or card, or pay cash at the cashier.</p></li>
<li><h3>The cashier confirms</h3><p>Your order reaches the bar the moment it is confirmed.</p></li>
<li><h3>Your server serves</h3><p>Drinks arrive at your table. Follow every step live.</p></li>
</ol></section>
<section class="section"><h2>Tonight's signatures</h2><div class="signatures">{signature}</div>
<p><a href="/order">See the full menu</a></p></section>"""
    return layout(req, "Home", body)


def order_form(req, service, values=None, error=None, walk_in=False):
    values = values or {}
    groups = {}
    for item in service.menu.list_all():
        groups.setdefault(item.category, []).append(item)
    sections = ""
    for category, items in groups.items():
        rows = ""
        for item in items:
            qty = values.get(f"qty_{item.record_id}", "0")
            note = ""
            if not item.orderable:
                note = '<span class="muted">Sold out</span>'
            elif item.is_low_stock:
                note = f'<span class="badge low">{item.stock} left</span>'
            disabled = "" if item.orderable else " disabled"
            rows += (f'<div class="menu-item{"" if item.orderable else " off"}">'
                     f'<div class="mi-name"><strong>{esc(item.name)}</strong> {note}</div>'
                     f'<span class="leader"></span><span class="price">{peso(item.price)}</span>'
                     f'<div class="stepper"><button type="button" class="step" data-dir="-1" aria-label="Fewer {esc(item.name)}"{disabled}>−</button>'
                     f'<input type="number" min="0" max="{min(item.stock, 99)}" name="qty_{esc(item.record_id)}" '
                     f'value="{esc(qty)}" data-price="{item.price}" data-name="{esc(item.name)}" '
                     f'aria-label="Quantity of {esc(item.name)}"{disabled}>'
                     f'<button type="button" class="step" data-dir="1" aria-label="More {esc(item.name)}"{disabled}>+</button></div></div>')
        sections += f'<section class="menu-group"><h3>{esc(category)}</h3>{rows}</section>'
    tables = [(t.record_id, f"{t.record_id} · {t.zone}, seats {t.seats}") for t in service.tables.list_all()]
    servers = service.staff.available_servers()
    chosen = values.get("server_id", "ANY")
    choices = ('<label class="pill"><input type="radio" name="server_id" value="ANY"'
               f'{" checked" if chosen in ("ANY", "") else ""}><span>Any available server</span></label>')
    choices += "".join(
        f'<label class="pill"><input type="radio" name="server_id" value="{esc(s.record_id)}"'
        f'{" checked" if chosen == s.record_id else ""}><span>{esc(s.name)}</span></label>' for s in servers)
    if not servers:
        choices = '<p class="muted">No server is on duty right now.</p>'
    method = values.get("payment_method", "Online" if not walk_in else "Cash")
    if walk_in:
        pay_choice = '<input type="hidden" name="payment_method" value="Cash"><p class="muted">Walk-in guests pay cash at the cashier.</p>'
    else:
        pay_choice = (
            '<div class="pay-options">'
            f'<label class="pay-card"><input type="radio" name="payment_method" value="Online"{" checked" if method == "Online" else ""}>'
            '<span><strong>Pay online</strong><small>GCash, Maya or card, right after you send the order</small></span></label>'
            f'<label class="pay-card"><input type="radio" name="payment_method" value="Cash"{" checked" if method == "Cash" else ""}>'
            '<span><strong>Pay cash</strong><small>Pay at the cashier counter</small></span></label></div>')
    action = "/orders/new" if walk_in else "/order"
    heading = "Walk-in order" if walk_in else "Order drinks"
    intro = ("Take an order for a guest at the counter." if walk_in
             else "Choose your drinks, then your table and server. The cashier confirms and your server brings it over.")
    button = "Create order" if walk_in else "Send order"
    body = f"""<div class="page-head"><h1>{heading}</h1><p class="muted">{intro}</p></div>{flash_html(error)}
<form method="post" action="{action}" id="order-form" class="order-layout">
<div class="menu-col">{sections}</div>
<aside class="summary"><div class="summary-inner">
<h2>Your order</h2>
<ul id="cart" class="cart"><li class="muted">Nothing selected yet.</li></ul>
<div class="cart-total"><span>Total</span><strong id="total">₱0.00</strong></div>
<label>Name<input name="customer_name" value="{esc(values.get("customer_name", "Walk-in guest" if walk_in else ""))}" required maxlength="50"></label>
<label>Table{select_html("table_id", tables, values.get("table_id", ""))}</label>
<fieldset><legend>Server</legend><div class="pills">{choices}</div></fieldset>
<fieldset><legend>Payment</legend>{pay_choice}</fieldset>
<label>Notes <span class="hint">optional</span><input name="notes" value="{esc(values.get("notes", ""))}" maxlength="150"></label>
<button class="btn wide">{button}</button>
</div></aside></form>
"""
    return layout(req, heading, body)


def pay_page(req, service, order, values=None, error=None):
    values = values or {}
    key = service.track_key(order.record_id)
    picked = values.get("channel", "GCash")
    options = "".join(
        f'<label class="pill"><input type="radio" name="channel" value="{key}"{" checked" if picked == key else ""}>'
        f'<span>{esc(label)}</span></label>' for key, label in CHANNELS)
    body = f"""<div class="narrow"><div class="page-head"><h1>Pay online</h1>
<p class="muted">Order {esc(order.record_id)} · {esc(order.customer_name)} · Table {esc(order.table_id)}</p></div>{flash_html(error)}
<div class="receipt"><div class="cart-total"><span>Amount due</span><strong>{peso(order.total)}</strong></div></div>
<form method="post" action="/pay/{esc(order.record_id)}?k={key}" class="stack card">
<fieldset><legend>Pay with</legend><div class="pills">{options}</div></fieldset>
<label>Mobile number or card number<input name="account" value="{esc(values.get("account", ""))}" required inputmode="numeric" autocomplete="off" placeholder="09xx xxx xxxx or card number">
<span class="hint">Demo only. Use any 11-digit number starting with 09, or the test card 4242 4242 4242 4242. The full number is never saved, only the last 4 digits.</span></label>
<button class="btn wide">Pay {peso(order.total)}</button>
<a class="btn ghost wide" href="/track/{esc(order.record_id)}?k={key}">Pay later</a></form>
</div>"""
    return layout(req, "Pay online", body)


def order_progress(order):
    if order.status == "Voided":
        return f'<p>{badge("Voided")} This order was voided by the owner.</p>'
    if order.status == "Cancelled":
        return f'<p>{badge("Cancelled")} This order was cancelled.</p>'
    reached = STEPS.index(order.status)
    return '<ol class="progress">' + "".join(
        f'<li class="{"done" if i <= reached else ""}"><span>{esc(STEP_LABELS[s])}</span></li>'
        for i, s in enumerate(STEPS)) + "</ol>"


def lines_table(order):
    rows = [(esc(l.name), l.quantity, peso(l.unit_price), peso(l.subtotal)) for l in order.lines]
    rows.append(("<strong>Total</strong>", "", "", f"<strong>{peso(order.total)}</strong>"))
    return table_html(["Drink", "Qty", "Price", "Subtotal"], rows, numeric=(1, 2, 3))


def timeline(order, staff_view=False):
    """Every step an order went through, with the time it happened."""
    items = "".join(
        f'<li><time>{esc(e["at"][5:16])}</time> <span>{esc(e["event"])}</span>'
        f'{(" <small class=muted>by " + esc(e["by"]) + "</small>") if staff_view and e.get("by") else ""}</li>'
        for e in order.history)
    return f'<ol class="timeline">{items}</ol>'


def track_lookup(req, error=None):
    body = f"""<div class="narrow"><div class="page-head"><h1>Track your order</h1>
<p class="muted">Your order number and code are on the page you saw after ordering. <a href="/history">See my orders on this phone</a>.</p></div>{flash_html(error)}
<form class="stack card" method="get" action="/track">
<label>Order number<input name="id" placeholder="Example: O013" required autocapitalize="characters"></label>
<label>Order code<input name="code" placeholder="8 letters and numbers" required autocomplete="off"></label>
<button class="btn">Check status</button></form></div>"""
    return layout(req, "Track order", body)


def payment_panel(order, key=""):
    if order.paid:
        return (f'<div class="card"><h3>Payment received</h3><p>{pay_badge(order)}</p>'
                f'<p class="muted">{esc(order.payment_detail)}</p></div>')
    if not order.is_open and order.status != "Served":
        return ""
    if order.payment_method == "Online":
        return (f'<div class="card alert-card"><h3>Payment needed</h3>'
                f'<p>Pay online so the cashier can confirm your order.</p>'
                f'<a class="btn" href="/pay/{esc(order.record_id)}?k={key}">Pay {peso(order.total)} online</a></div>')
    return ('<div class="card"><h3>Pay with cash</h3>'
            f'<p>Please pay {peso(order.total)} at the cashier counter.</p></div>')


def track_page(req, service, order, just_placed=False):
    intro = ""
    if just_placed:
        intro = flash_html(f"Order sent. Your order number is {order.record_id}. Keep this page open to follow it.", "ok")
    key = service.track_key(order.record_id)
    void_note = (f'<div class="card"><h3>Why was it voided?</h3><p>{esc(order.void_reason)}</p>'
                 + ('<p class="muted">You paid for this order. Please see the cashier for your refund.</p>' if order.paid else "")
                 + "</div>") if order.status == "Voided" else ""
    body = f"""{intro}<div class="page-head"><h1>Order {esc(order.record_id)}</h1>
<p class="muted">Table {esc(order.table_id)} · Server {esc(server_name(service, order.server_id))} · {pay_badge(order)}</p>
<p class="muted">Order code <strong>{esc(key)}</strong> · <a href="/history">My orders</a></p></div>
<div id="save-order" data-id="{esc(order.record_id)}" data-key="{esc(key)}" hidden></div>
{order_progress(order)}
<div class="two-col"><div>{lines_table(order)}<h3 class="gap">Order history</h3>{timeline(order)}</div><div>{payment_panel(order, key)}{void_note}</div></div>
<p class="muted">This page refreshes by itself every few seconds.</p>"""
    return layout(req, f"Order {order.record_id}", body, refresh=8 if order.is_open else None)


def history_page(req):
    body = """<div class="page-head"><h1>My orders</h1>
<p class="muted">Orders you placed on this phone or computer. They are saved in your browser, so nobody else sees them.</p></div>
<div id="history-root" aria-live="polite"><p class="muted">Loading your orders...</p></div>
<noscript><p>Please turn on JavaScript to see your saved orders, or use <a href="/track">Track order</a>.</p></noscript>
<p><a class="btn" href="/order">Order drinks</a> <button type="button" id="clear-history" class="btn ghost" hidden>Clear this list</button></p>"""
    return layout(req, "My orders", body)


# --------------------------------------------------------------------------
# Staff pages
# --------------------------------------------------------------------------
def login_page(req, error=None, staff_id=""):
    body = f"""<div class="narrow"><div class="page-head"><h1>Staff sign in</h1>
<p class="muted">Servers and cashiers only.</p></div>{flash_html(error)}
<form class="stack card" method="post" action="/staff/login">
<label>Staff ID<input name="staff_id" value="{esc(staff_id)}" placeholder="Example: SRV01" required autocomplete="username"></label>
<label>PIN<input type="password" name="pin" inputmode="numeric" required autocomplete="current-password"></label>
<button class="btn wide">Sign in</button></form></div>"""
    return layout(req, "Staff sign in", body)


def server_page(req, service, orders):
    """Servers only see orders assigned to them and can only mark them served."""
    deliver = [o for o in orders if o.status == "Ready"]
    coming = [o for o in orders if o.status in ("Pending", "Confirmed")]
    done = [o for o in orders if o.status == "Served"][:5]

    def card(o):
        items = "".join(f"<li>{l.quantity} × {esc(l.name)}</li>" for l in o.lines)
        note = f'<p class="muted">Note: {esc(o.notes)}</p>' if o.notes else ""
        zone = service.tables.get(o.table_id).zone if service.tables.exists(o.table_id) else ""
        if o.status == "Ready":
            action = post_button(f"/orders/{o.record_id}/status", "Mark served", "",
                                 {"status": "Served", "return_to": "/server"})
        elif o.status == "Pending":
            action = '<span class="muted">Waiting for the cashier to confirm.</span>'
        elif o.status == "Confirmed":
            action = '<span class="muted">Being prepared at the bar.</span>'
        else:
            action = ""
        return (f'<div class="order-card{" ready" if o.status == "Ready" else ""}">'
                f'<div class="row"><h3>Table {esc(o.table_id)} <small class="muted">{esc(zone)}</small></h3>{badge(o.status)}</div>'
                f'<div class="muted">{esc(o.record_id)} · {esc(o.customer_name)}</div>'
                f'<ul class="plain">{items}</ul>{note}<div>{action}</div></div>')

    def block(title, items, empty):
        content = "".join(card(o) for o in items) or f'<p class="muted">{empty}</p>'
        return f'<section class="section"><h2>{title}</h2><div class="grid wide">{content}</div></section>'

    body = (f'<div class="page-head"><h1>My orders</h1><p class="muted">Signed in as {esc(req.actor.name)}. '
            'You only see orders assigned to you. This page refreshes by itself.</p></div>'
            + block("Deliver now", deliver, "No drinks are ready yet.")
            + block("On the way", coming, "Nothing waiting.")
            + block("Recently served", done, "Nothing served yet."))
    return layout(req, "My orders", body, refresh=10)


def status_buttons(order, return_to, prefix="", allow_void=False):
    """Next-step and cancel buttons. ``prefix`` is '/owner' on the owner site;
    ``allow_void`` adds the owner-only Void link (works even on served orders)."""
    buttons = ""
    if order.status in NEXT_ACTION:
        status, label = NEXT_ACTION[order.status]
        if status == "Confirmed" and order.awaiting_payment:
            buttons += '<span class="badge unpaid">Needs online payment</span>'
        else:
            label = "Accept order" if (prefix and status == "Confirmed") else label
            buttons += post_button(f"{prefix}/orders/{order.record_id}/status", label, "",
                                   {"status": status, "return_to": return_to})
    if order.is_open:
        buttons += post_button(f"{prefix}/orders/{order.record_id}/status",
                               "Decline" if prefix and order.status == "Pending" else "Cancel", "danger",
                               {"status": "Cancelled", "return_to": return_to})
    if allow_void and order.status not in ("Cancelled", "Voided"):
        buttons += f'<a class="btn small danger" href="{prefix}/orders/{order.record_id}/void">Void</a>'
    return buttons


def cashier_dashboard(req, service, data):
    today = data["today"]
    pending = data["pending"]
    queue = table_html(
        ["Order", "Table", "Customer", "Server", "Payment", "Total", "Actions"],
        [(f'<a href="/orders/{o.record_id}">{esc(o.record_id)}</a>', esc(o.table_id), esc(o.customer_name),
          esc(server_name(service, o.server_id)), pay_badge(o), peso(o.total),
          f'<div class="actions-cell">{status_buttons(o, "/cashier")}</div>') for o in pending],
        numeric=(5,), cards=True)
    board_rows = []
    for server, load in data["servers"]:
        toggle = post_button(f"/manage/staff/{server.record_id}/duty",
                             "Set off duty" if server.on_duty else "Set on duty", "ghost",
                             {"on_duty": "" if server.on_duty else "on", "return_to": "/cashier"})
        state = badge("On duty", "paid") if server.on_duty else badge("Off duty", "unpaid")
        board_rows.append((esc(server.name), state, load, toggle))
    board = table_html(["Server", "Status", "Open orders", ""], board_rows, numeric=(2,))
    low = "".join(f"<li>{esc(i.name)}: {i.stock} left</li>" for i in data["low_stock"]) or "<li>All stocked.</li>"
    alert = " alert" if pending else ""
    body = f"""<div class="page-head"><h1>Cashier dashboard</h1><p class="muted">Online orders land here. Confirm them and your servers take over.</p></div>
<div class="grid stats">
<div class="stat{alert}"><b>{len(pending)}</b>Online orders waiting</div>
<div class="stat{" alert" if data["awaiting_payment"] else ""}"><b>{len(data["awaiting_payment"])}</b>Awaiting online payment</div>
<div class="stat"><b>{data["open_count"]}</b>Open orders</div>
<div class="stat"><b>{peso(today["total"])}</b>Sales today</div></div>
<section class="section"><h2>Online order queue</h2>{queue}
<p class="muted">New orders appear here. This page refreshes every 10 seconds.</p></section>
<div class="two-col section">
<div><h2>Servers</h2>{board}</div>
<div class="card"><h3>Low stock</h3><ul class="plain">{low}</ul><p><a href="/manage/menu">Manage menu and stock</a></p>
<h3>Today by payment</h3><p>Online {peso(today["online"])}<br>Cash {peso(today["cash"])}</p></div></div>"""
    return layout(req, "Dashboard", body, refresh=10, pending=len(pending))


def orders_page(req, service, orders, keyword="", status="", source="", payment=""):
    status_opts = [("", "Any status")] + [(s, s) for s in ("Pending", "Confirmed", "Ready", "Served", "Cancelled", "Voided")]
    source_opts = [("", "Any source"), ("online", "Online"), ("walk-in", "Walk-in")]
    pay_opts = [("", "Any payment"), ("Online", "Online"), ("Cash", "Cash"), ("Unpaid", "Unpaid")]
    rows = []
    for o in orders:
        rows.append((f'<a href="/orders/{o.record_id}">{esc(o.record_id)}</a>', esc(o.created_at[5:16]),
                     esc(o.table_id), esc(o.customer_name), esc(server_name(service, o.server_id)),
                     badge(o.source, "online" if o.source == "online" else ""), badge(o.status),
                     pay_badge(o), peso(o.total),
                     f'<div class="actions-cell">{status_buttons(o, "/orders")}</div>'))
    body = f"""<div class="page-head row"><h1>Orders</h1><a class="btn" href="/orders/new">New walk-in order</a></div>
<form class="filters" method="get" action="/orders">
<label>Search by ID, customer, table or drink<input name="q" value="{esc(keyword)}"></label>
<label>Status{select_html("status", status_opts, status, required=False)}</label>
<label>Source{select_html("source", source_opts, source, required=False)}</label>
<label>Payment{select_html("payment", pay_opts, payment, required=False)}</label>
<button class="btn ghost">Search</button></form>
{table_html(["Order", "Time", "Table", "Customer", "Server", "Source", "Status", "Payment", "Total", "Actions"], rows, numeric=(8,), cards=True)}"""
    return layout(req, "Orders", body)


def order_detail(req, service, order, values=None, error=None):
    values = values or {}
    servers = [(s.record_id, f"{s.name}{'' if s.on_duty else ' (off duty)'}") for s in service.staff.servers()]
    tables = [(t.record_id, f"{t.record_id} · {t.zone}") for t in service.tables.list_all()]
    if order.paid:
        pay = f"<p>{pay_badge(order)}</p><p class='muted'>{esc(order.payment_detail)}</p>"
    elif order.status in ("Cancelled", "Voided"):
        pay = f"<p class='muted'>This order was {order.status.lower()}.</p>"
    else:
        note = ("The guest has not paid online yet. They can pay from their tracking page, or you can take cash."
                if order.payment_method == "Online" else "Cash order. Take the payment at the counter.")
        pay = (f"<p>{pay_badge(order)}</p><p class='muted'>{note}</p>"
               + post_button(f"/orders/{order.record_id}/cash", f"Cash received {peso(order.total)}"))
    assign = ""
    if order.is_open:
        assign = (f'<form class="filters" method="post" action="/orders/{order.record_id}/assign">'
                  f'<label>Assigned server{select_html("server_id", servers, order.server_id)}</label>'
                  f'<button class="btn ghost">Reassign</button></form>')
    body = f"""<div class="page-head row"><h1>Order {esc(order.record_id)}</h1>
<div class="actions-cell">{status_buttons(order, f"/orders/{order.record_id}")}</div></div>
{flash_html(error)}<p class="muted">{esc(order.created_at)} · {badge(order.source)} · {badge(order.status)} · Table {esc(order.table_id)}
· Server {esc(server_name(service, order.server_id))} · {esc(order.customer_name)}</p>
{order_progress(order)}
<div class="two-col"><div>{lines_table(order)}</div>
<div class="card"><h3>Payment</h3>{pay}</div></div>
<section class="section"><h2>Order history</h2>{timeline(order, True)}</section>
<section class="section"><h2>Server</h2>{assign or '<p class="muted">This order is closed.</p>'}</section>
<section class="section"><h2>Edit details</h2>
<form class="stack" method="post" action="/orders/{order.record_id}/edit">
<div class="form-grid">
<label>Customer name<input name="customer_name" value="{esc(values.get("customer_name", order.customer_name))}" required></label>
<label>Table{select_html("table_id", tables, values.get("table_id", order.table_id))}</label>
<label>Notes<input name="notes" value="{esc(values.get("notes", order.notes))}"></label></div>
<div class="actions"><button class="btn">Save changes</button>
<a class="btn danger" href="/orders/{order.record_id}/delete">Delete order</a></div></form></section>"""
    return layout(req, f"Order {order.record_id}", body)


# --------------------------------------------------------------------------
# Generic management pages (menu, tables, staff)
# --------------------------------------------------------------------------
def cell_text(record, attr):
    value = getattr(record, attr)
    if isinstance(value, bool):
        return badge("Yes", "paid") if value else badge("No", "unpaid")
    if attr in MONEY_COLUMNS:
        return peso(value)
    if attr == "role":
        return badge(value, "online" if value == "Cashier" else "")
    return esc(value)


def manage_list(req, service, entity, records, keyword=""):
    config = ENTITIES[entity]
    headers = [label for _, label in config["columns"]] + (["Open orders"] if entity == "staff" else []) + ["Actions"]
    rows = []
    for record in records:
        cells = [cell_text(record, attr) for attr, _ in config["columns"]]
        rid = record.record_id
        extra = ""
        if entity == "menu":
            if record.is_low_stock:
                cells[4] += " " + badge("Low", "low")
            extra = (f'<form class="inline" method="post" action="/manage/menu/{rid}/restock">'
                     '<input type="number" name="quantity" min="1" value="10" style="width:70px" aria-label="Restock quantity">'
                     ' <button class="btn small ghost">Restock</button></form>')
        elif entity == "staff":
            cells.append(str(service.orders.open_load(rid)) if record.role == "Server" else "-")
            extra = post_button(f"/manage/staff/{rid}/duty", "Set off duty" if record.on_duty else "Set on duty",
                                "ghost", {"on_duty": "" if record.on_duty else "on"})
        actions = (f'<div class="actions-cell">{extra}<a class="btn small ghost" href="/manage/{entity}/{rid}/edit">Edit</a>'
                   f'<a class="btn small danger" href="/manage/{entity}/{rid}/delete">Delete</a></div>')
        rows.append(cells + [actions])
    money = {i for i, (attr, _) in enumerate(config["columns"]) if attr in MONEY_COLUMNS}
    body = f"""<div class="page-head row"><h1>{esc(config["title"])}</h1>
<a class="btn" href="/manage/{entity}/new">Add {esc(config["single"])}</a></div>
<form class="filters" method="get" action="/manage/{entity}">
<label>Search by ID or keyword<input name="q" value="{esc(keyword)}"></label>
<button class="btn ghost">Search</button></form>
{table_html(headers, rows, numeric=money)}
<p class="muted">{len(records)} record(s) shown.</p>"""
    return layout(req, config["title"], body)


def manage_form(req, service, entity, mode, record=None, values=None, error=None):
    config = ENTITIES[entity]
    values = values or {}
    parts = []
    for spec in config["fields"]:
        if not spec[mode]:
            continue
        name, kind = spec["name"], spec["kind"]
        if name in values:
            current = values[name]
        elif record is not None and name not in ("pin", "id"):
            current = getattr(record, name)
        else:
            current = ""
        required = " required" if spec["required"] and not (mode == "edit" and name == "pin") else ""
        hint = f' <span class="hint">{esc(spec["hint"])}</span>' if spec["hint"] else ""
        if kind == "checkbox":
            on = current in (True, "on", "true", "True") or (record is None and not values and name == "available")
            parts.append(f'<label class="check"><input type="checkbox" name="{name}"{" checked" if on else ""}> {esc(spec["label"])}</label>')
        elif kind == "select":
            options = [(o, o) for o in spec["options"]]
            parts.append(f'<label>{esc(spec["label"])}{select_html(name, options, current, bool(required))}</label>')
        else:
            html_type = {"number": "number", "password": "password"}.get(kind, "text")
            step = ' step="any"' if kind == "number" else ""
            parts.append(f'<label>{esc(spec["label"])}{hint}<input type="{html_type}"{step} name="{name}" value="{esc(current)}"{required} autocomplete="off"></label>')
    title = f"{'Add' if mode == 'create' else 'Edit'} {config['single']}"
    sub = f'<p class="muted">ID: {esc(record.record_id)}</p>' if record else ""
    action = f"/manage/{entity}/new" if mode == "create" else f"/manage/{entity}/{record.record_id}/edit"
    body = f"""<div class="narrow"><div class="page-head"><h1>{esc(title)}</h1>{sub}</div>{flash_html(error)}
<form class="stack card" method="post" action="{action}">
{"".join(parts)}<div class="actions"><button class="btn">Save</button>
<a class="btn ghost" href="/manage/{entity}">Cancel</a></div></form></div>"""
    return layout(req, title, body)


def confirm_delete(req, what, action, cancel_url):
    body = f"""<div class="narrow"><div class="page-head"><h1>Delete this record?</h1></div>
<div class="card"><p><strong>{esc(what)}</strong></p>
<p class="muted">This cannot be undone.</p>
<div class="actions">{post_button(action, "Yes, delete it", "danger")}
<a class="btn ghost" href="{esc(cancel_url)}">Keep it</a></div></div></div>"""
    return layout(req, "Confirm delete", body)


def reports_page(req, report, period):
    top = table_html(["Drink", "Qty sold", "Sales"], [(esc(n), q, peso(s)) for n, q, s in report["top_items"]], numeric=(1, 2))
    per_table = table_html(["Table", "Paid orders"], [(esc(t), c) for t, c in report["per_table"]], numeric=(1,))
    servers = table_html(["Server", "Orders", "Sales"], [(esc(n), c, peso(s)) for n, c, s in report["by_server"]], numeric=(1, 2))
    daily = table_html(["Date", "Orders", "Cash", "Online", "Total"],
                       [(esc(d), v["orders"], peso(v["cash"]), peso(v["online"]), peso(v["cash"] + v["online"]))
                        for d, v in report["daily"]], numeric=(1, 2, 3, 4))
    now = datetime.now()
    body = f"""<div class="page-head"><h1>Sales reports</h1></div>
<form class="filters" method="get" action="/reports">
<label>Day (2026-11-19) or month (2026-11)<input name="period" value="{esc(period)}" required></label>
<button class="btn ghost">Show report</button>
<a class="btn ghost" href="/reports?period={now.strftime('%Y-%m-%d')}">Today</a>
<a class="btn ghost" href="/reports?period={now.strftime('%Y-%m')}">This month</a>
<a class="btn" href="/reports/export?period={esc(period)}">Export CSV</a></form>
<div class="grid stats">
<div class="stat"><b>{peso(report["total"])}</b>Total sales ({report["orders"]} paid orders)</div>
<div class="stat"><b>{peso(report["online"])}</b>Online payments</div>
<div class="stat"><b>{peso(report["cash"])}</b>Cash payments</div></div>
<section class="section"><h2>By day</h2>{daily}</section>
<div class="two-col section"><div><h2>Top drinks</h2>{top}</div><div><h2>Orders per table</h2>{per_table}</div></div>
<section class="section"><h2>By server</h2>{servers}</section>"""
    return layout(req, "Reports", body)


def message_page(req, title, text):
    return layout(req, title, f'<div class="narrow"><div class="page-head"><h1>{esc(title)}</h1></div><p>{esc(text)}</p><p><a class="btn ghost" href="/">Go to the home page</a></p></div>')


# --------------------------------------------------------------------------
# OWNER SITE (private): accept orders, void, same menu, sales
# --------------------------------------------------------------------------
def items_summary(order, limit=3):
    parts = [f"{l.quantity} × {l.name}" for l in order.lines]
    text = ", ".join(parts[:limit]) + (f" +{len(parts) - limit} more" if len(parts) > limit else "")
    return esc(text)


def owner_login_page(req, service, error=None, staff_id=""):
    setup = ""
    if not service.staff.owners():
        setup = flash_html("No owner account exists yet. On the server run: python manage.py create-owner")
    body = f"""<div class="narrow"><div class="page-head"><h1>Owner sign in</h1>
<p class="muted">Private area. Only the owner can enter.</p></div>{flash_html(error)}{setup}
<form class="stack card" method="post" action="/owner/login">
<label>Owner ID<input name="staff_id" value="{esc(staff_id)}" placeholder="Example: OWN01" required autocomplete="username" autocapitalize="characters"></label>
<label>Password<input type="password" name="pin" required autocomplete="current-password"></label>
<button class="btn wide">Sign in</button></form></div>"""
    return layout(req, "Owner sign in", body, staff_area=True)


def sales_stats(report):
    void_note = f' ({peso(report["voided_total"])} to refund)' if report["voided_total"] else ""
    return f"""<div class="grid stats">
<div class="stat"><b>{peso(report["total"])}</b>Total sales ({report["orders"]} paid orders)</div>
<div class="stat"><b>{peso(report["cash"])}</b>Cash</div>
<div class="stat"><b>{peso(report["online"])}</b>Online</div>
<div class="stat"><b>{peso(report["average"])}</b>Average order</div>
<div class="stat{" alert" if report["voided"] else ""}"><b>{len(report["voided"])}</b>Voided orders{esc(void_note)}</div></div>"""


def order_rows(orders, with_link_base="/owner/orders", prefix="/owner", back="/owner", void=True):
    return [(f'<a href="{with_link_base}/{o.record_id}">{esc(o.record_id)}</a>', esc(o.created_at[5:16]),
             esc(o.table_id), esc(o.customer_name), items_summary(o), badge(o.status), pay_badge(o),
             peso(o.total),
             f'<div class="actions-cell">{status_buttons(o, back, prefix, void)}</div>') for o in orders]


ORDER_HEADERS = ["Order", "Time", "Table", "Customer", "Items", "Status", "Payment", "Total", "Actions"]


def owner_dashboard(req, service, data):
    today = data["today"]
    pending = service.orders.newest_first([o for o in service.orders.open_orders() if o.status == "Pending"])
    active = service.orders.newest_first([o for o in service.orders.open_orders() if o.status != "Pending"])
    body = f"""<div class="page-head"><h1>Owner dashboard</h1>
<p class="muted">New orders wait here until you accept them. This page refreshes every 10 seconds.</p></div>
<div class="grid stats">
<div class="stat{" alert" if pending else ""}"><b>{len(pending)}</b>Orders to accept</div>
<div class="stat"><b>{len(active)}</b>In progress</div>
<div class="stat"><b>{peso(today["total"])}</b><a href="/owner/today">Sales today</a></div>
<div class="stat"><b>{len(today["voided"])}</b>Voided today</div></div>
<section class="section"><h2>Orders to accept</h2>
{table_html(ORDER_HEADERS, order_rows(pending), numeric=(7,), cards=True)}</section>
<section class="section"><h2>In progress</h2>
{table_html(ORDER_HEADERS, order_rows(active), numeric=(7,), cards=True)}</section>
<p class="muted">Low stock: {esc(", ".join(f"{i.name} ({i.stock})" for i in data["low_stock"]) or "nothing")}. <a href="/owner/menu">Open menu</a></p>"""
    return layout(req, "Owner dashboard", body, refresh=10, pending=len(pending))


def owner_orders_page(req, service, orders, f):
    status_opts = [("", "Any status")] + [(s, s) for s in ("Pending", "Confirmed", "Ready", "Served", "Cancelled", "Voided")]
    pay_opts = [("", "Any payment"), ("Online", "Online"), ("Cash", "Cash"), ("Unpaid", "Unpaid")]
    shown = orders[:200]
    today = datetime.now().strftime("%Y-%m-%d")
    body = f"""<div class="page-head"><h1>Orders &amp; history</h1>
<p class="muted">Every order ever placed, newest first. Open one to see its full tracking history.</p></div>
<form class="filters" method="get" action="/owner/orders">
<label>Search ID, customer, table or drink<input name="q" value="{esc(f["q"])}"></label>
<label>Day or month<input name="date" value="{esc(f["date"])}" placeholder="{today}"></label>
<label>Status{select_html("status", status_opts, f["status"], required=False)}</label>
<label>Payment{select_html("payment", pay_opts, f["payment"], required=False)}</label>
<button class="btn ghost">Search</button>
<a class="btn ghost" href="/owner/orders?date={today}">Today</a></form>
{table_html(ORDER_HEADERS, order_rows(shown, back="/owner/orders"), numeric=(7,), cards=True)}
<p class="muted">{len(shown)} of {len(orders)} order(s) shown.</p>"""
    return layout(req, "Orders", body)


def owner_order_page(req, service, order):
    back = f"/owner/orders/{order.record_id}"
    if order.paid:
        pay = f"<p>{pay_badge(order)}</p><p class='muted'>{esc(order.payment_detail)}</p>"
    elif order.status in ("Cancelled", "Voided"):
        pay = f"<p class='muted'>This order was {order.status.lower()}.</p>"
    else:
        pay = (f"<p>{pay_badge(order)}</p>"
               + post_button(f"/owner/orders/{order.record_id}/cash", f"Cash received {peso(order.total)}",
                             "", {"return_to": back}))
    void = ""
    if order.status == "Voided":
        refund = " The guest paid, so a refund is due." if order.paid else ""
        void = (f'<div class="card alert-card"><h3>Voided</h3><p>{esc(order.void_reason)}</p>'
                f'<p class="muted">By {esc(order.voided_by)} · {esc(order.voided_at)}.{refund}</p></div>')
    body = f"""<div class="page-head row"><h1>Order {esc(order.record_id)}</h1>
<div class="actions-cell">{status_buttons(order, back, "/owner", True)}</div></div>
<p class="muted">{esc(order.created_at)} · {badge(order.source)} · {badge(order.status)} · Table {esc(order.table_id)}
· Server {esc(server_name(service, order.server_id))} · {esc(order.customer_name)}</p>
{f'<p class="muted">Note: {esc(order.notes)}</p>' if order.notes else ""}
{order_progress(order)}
<div class="two-col"><div>{lines_table(order)}</div><div class="card"><h3>Payment</h3>{pay}</div></div>
{void}
<section class="section"><h2>Order history</h2>{timeline(order, True)}</section>
<p><a class="btn ghost" href="/owner/orders">Back to all orders</a></p>"""
    return layout(req, f"Order {order.record_id}", body)


def owner_void_page(req, service, order, values=None, error=None):
    values = values or {}
    warnings = []
    if order.paid:
        warnings.append("This order is paid. It will be removed from sales and marked <strong>refund due</strong>.")
    if order.status == "Served":
        warnings.append("It was already served, so the drinks are <strong>not</strong> returned to stock.")
    elif order.is_open:
        warnings.append("The drinks go back into stock.")
    notes = "".join(f"<li>{w}</li>" for w in warnings)
    body = f"""<div class="narrow"><div class="page-head"><h1>Void order {esc(order.record_id)}?</h1></div>{flash_html(error)}
<div class="card"><p><strong>{esc(order.customer_name)}</strong> · Table {esc(order.table_id)} · {peso(order.total)} · {badge(order.status)}</p>
<ul class="plain">{notes}</ul>
<form class="stack" method="post" action="/owner/orders/{esc(order.record_id)}/void">
<label>Reason (required, shown to the guest and kept in the history)
<input name="reason" value="{esc(values.get("reason", ""))}" required minlength="3" maxlength="120" placeholder="Example: wrong drink, guest left, duplicate order"></label>
<div class="actions"><button class="btn danger">Void this order</button>
<a class="btn ghost" href="/owner/orders/{esc(order.record_id)}">Keep it</a></div></form></div></div>"""
    return layout(req, "Void order", body)


def owner_menu_page(req, service):
    groups = {}
    for item in service.menu.list_all():
        groups.setdefault(item.category, []).append(item)
    sections = ""
    for category, items in groups.items():
        rows = []
        for item in items:
            stock = str(item.stock) + (" " + badge("Low", "low") if item.is_low_stock else "")
            toggle = post_button(f"/owner/menu/{item.record_id}/availability",
                                 "Hide" if item.available else "Show", "ghost",
                                 {"available": "" if item.available else "on"})
            restock = (f'<form class="inline" method="post" action="/owner/menu/{item.record_id}/restock">'
                       '<input type="number" name="quantity" min="1" value="10" class="qty-small" aria-label="Restock quantity">'
                       ' <button class="btn small ghost">Restock</button></form>')
            rows.append((esc(item.name), peso(item.price), stock,
                         badge("Yes", "paid") if item.available else badge("Hidden", "unpaid"),
                         f'<div class="actions-cell">{toggle}{restock}</div>'))
        sections += (f'<section class="section"><h2>{esc(category)}</h2>'
                     + table_html(["Drink", "Price", "Stock", "Orderable", ""], rows, numeric=(1,)) + "</section>")
    body = f"""<div class="page-head"><h1>Menu</h1>
<p class="muted">The same menu guests see on the website. Hide a drink to stop orders, or restock it. The cashier edits names and prices.</p></div>{sections}"""
    return layout(req, "Menu", body)


def owner_today_page(req, service, report):
    rows = order_rows(report["orders_list"], back="/owner/today")
    voided = order_rows(report["voided"], back="/owner/today", void=False)
    top = table_html(["Drink", "Qty sold", "Sales"], [(esc(n), q, peso(s)) for n, q, s in report["top_items"]], numeric=(1, 2))
    servers = table_html(["Server", "Orders", "Sales"], [(esc(n), c, peso(s)) for n, c, s in report["by_server"]], numeric=(1, 2))
    body = f"""<div class="page-head"><h1>Today's sales</h1><p class="muted">{esc(report["period"])} · paid orders only, voided and cancelled orders are not counted.</p></div>
{sales_stats(report)}
<section class="section"><h2>Paid orders today</h2>{table_html(ORDER_HEADERS, rows, numeric=(7,), cards=True)}</section>
<div class="two-col section"><div><h2>Top drinks</h2>{top}</div><div><h2>By server</h2>{servers}</div></div>
<section class="section"><h2>Voided today</h2>{table_html(ORDER_HEADERS, voided, numeric=(7,), cards=True)}</section>"""
    return layout(req, "Today's sales", body, refresh=30)


def owner_sales_page(req, report, period):
    now = datetime.now()
    monthly = table_html(["Month", "Orders", "Sales"], [(esc(m), v["orders"], peso(v["total"])) for m, v in report["monthly"]], numeric=(1, 2))
    daily = table_html(["Date", "Orders", "Cash", "Online", "Total"],
                       [(esc(d), v["orders"], peso(v["cash"]), peso(v["online"]), peso(v["cash"] + v["online"]))
                        for d, v in reversed(report["daily"])], numeric=(1, 2, 3, 4))
    top = table_html(["Drink", "Qty sold", "Sales"], [(esc(n), q, peso(s)) for n, q, s in report["top_items"]], numeric=(1, 2))
    servers = table_html(["Server", "Orders", "Sales"], [(esc(n), c, peso(s)) for n, c, s in report["by_server"]], numeric=(1, 2))
    voided = table_html(["Order", "Date", "Customer", "Total", "Paid", "Reason", "By"],
                        [(f'<a href="/owner/orders/{o.record_id}">{esc(o.record_id)}</a>', esc(o.date), esc(o.customer_name),
                          peso(o.total), "Yes, refund due" if o.paid else "No", esc(o.void_reason), esc(o.voided_by))
                         for o in report["voided"]], numeric=(3,))
    body = f"""<div class="page-head"><h1>All sales</h1><p class="muted">Showing: <strong>{esc(report["period"])}</strong></p></div>
<form class="filters" method="get" action="/owner/sales">
<label>Period: all, a month (2026-11) or a day (2026-11-19)<input name="period" value="{esc(period)}" required></label>
<button class="btn ghost">Show</button>
<a class="btn ghost" href="/owner/sales?period=all">All time</a>
<a class="btn ghost" href="/owner/sales?period={now.strftime('%Y-%m')}">This month</a>
<a class="btn" href="/owner/sales/export?period={esc(period)}">Export CSV</a></form>
{sales_stats(report)}
<div class="two-col section"><div><h2>By month</h2>{monthly}</div><div><h2>Top drinks</h2>{top}</div></div>
<section class="section"><h2>By day</h2>{daily}</section>
<section class="section"><h2>By server</h2>{servers}</section>
<section class="section"><h2>Voided orders</h2>{voided}</section>"""
    return layout(req, "All sales", body)
