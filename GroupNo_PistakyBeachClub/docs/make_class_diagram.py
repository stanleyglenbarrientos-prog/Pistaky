"""Generate docs/class_diagram.png and .pdf (needs Graphviz 'dot' installed).

    python docs/make_class_diagram.py

The classes below mirror the code in pistaky/. Update this file if you change
a class, then run it again so the diagram always matches the code.
"""

import os
import subprocess
from html import escape

OUT = os.path.dirname(os.path.abspath(__file__))

# name: (stereotype, attributes, methods)
CLASSES = {
    "Record": ("abstract", ["-__record_id: str"],
               ["+record_id (property)", "+to_dict()*", "+from_dict(data)*", "+summary()*", "+matches(keyword)"]),
    "MenuItem": ("", ["-__name", "-__category", "-__price", "-__stock", "-__low_stock_level", "-__available"],
                 ["+take_stock(qty)", "+return_stock(qty)", "+is_low_stock", "+orderable"]),
    "Table": ("", ["-__seats", "-__zone"], []),
    "Staff": ("abstract", ["-__name", "-__pin_hash", "-__on_duty"],
              ["+pin (write-only)", "+check_pin(pin)", "+role*", "+permissions()*", "+can(permission)"]),
    "Server": ("", [], ["+role = 'Server'", "+permissions(): view_own, serve"]),
    "Cashier": ("", [], ["+role = 'Cashier'", "+permissions(): all back-office"]),
    "Owner": ("", [], ["+role = 'Owner'", "+permissions(): + orders.void, owner.site", "+_pin_ok(): 8+ char password"]),
    "Order": ("", ["-__table_id", "-__server_id", "-__customer_name", "-__source", "-__notes",
                   "-__payment_method (Online/Cash)", "-__status", "-__paid", "-__payment_detail",
                   "-__created_at", "-__lines", "-__history", "-__void_reason", "-__voided_by"],
              ["+move_to(status, by)", "+mark_paid(detail)", "+void(reason, by)", "+log(event, by)",
               "+total", "+is_open", "+counts_as_sale", "+awaiting_payment"]),
    "OrderLine": ("", ["-__item_id", "-__name", "-__unit_price", "-__quantity"], ["+subtotal"]),
    "Repository": ("abstract", [], ["+load()*", "+save(rows)*"]),
    "JsonRepository": ("", ["-__path", "+warnings"], ["+load()", "+save(rows)", "-__quarantine()"]),
    "SqliteRepository": ("", ["-__path", "-__collection", "+warnings"], ["+load() (imports old JSON once)", "+save(rows) (one transaction)"]),
    "BaseManager": ("abstract", ["-_repo: Repository", "-_records: dict"],
                    ["+record_class*", "+create(data)", "+add(record)", "+get(id)", "+list_all()",
                     "+search(keyword)", "+update(id, changes)", "+delete(id)", "+next_id()"]),
    "MenuManager": ("", [], ["+orderable()", "+low_stock()"]),
    "TableManager": ("", [], []),
    "StaffManager": ("", [], ["+available_servers()", "+authenticate(id, pin)"]),
    "OrderManager": ("", [], ["+for_server(id)", "+online_pending()", "+awaiting_payment()", "+open_load(id)"]),
    "ClubService": ("service", ["-__crud: dict", "+menu, tables, staff, orders"],
                    ["+login(id, pin)", "+place_order(...)", "+set_order_status(actor, id, status)",
                     "+assign_server(...)", "+pay_online(id, channel, account)", "+receive_cash(actor, id)",
                     "+void_order(owner, id, reason)", "+order_by_key(id, code)", "+public_status(tokens)",
                     "+server_board(actor)", "+sales_report(actor, all|month|day)", "+require(actor, permission)"]),
    "WebApp": ("web", ["+service", "+scope: all|public|private", "+sessions", "+failures (lockout)"],
               ["+handle(method, path, body, cookies, headers, ip)", "+same_origin(headers)", "routes -> views"]),
    "ClubError": ("exception", [], []),
    "ValidationError": ("", [], []),
    "DuplicateIDError": ("", [], []),
    "RecordNotFoundError": ("", [], []),
    "OutOfStockError": ("", [], []),
    "PaymentError": ("", [], []),
    "AuthenticationError": ("", [], []),
    "PermissionDeniedError": ("", [], []),
    "DataFileError": ("", [], []),
}

INHERITS = [  # (child, parent)
    ("MenuItem", "Record"), ("Table", "Record"), ("Staff", "Record"), ("Order", "Record"),
    ("Server", "Staff"), ("Cashier", "Staff"), ("Owner", "Staff"),
    ("JsonRepository", "Repository"), ("SqliteRepository", "Repository"),
    ("MenuManager", "BaseManager"), ("TableManager", "BaseManager"),
    ("StaffManager", "BaseManager"), ("OrderManager", "BaseManager"),
    ("ValidationError", "ClubError"), ("DuplicateIDError", "ClubError"),
    ("RecordNotFoundError", "ClubError"), ("OutOfStockError", "ClubError"),
    ("PaymentError", "ClubError"), ("AuthenticationError", "ClubError"),
    ("PermissionDeniedError", "ClubError"), ("DataFileError", "ClubError"),
]
OTHER = [  # (from, to, label, style)
    ("Order", "OrderLine", "1..*  composition", "diamond"),
    ("BaseManager", "Repository", "uses", "vee"),
    ("BaseManager", "Record", "manages", "vee"),
    ("ClubService", "BaseManager", "owns 4 managers", "diamond"),
    ("WebApp", "ClubService", "calls", "vee"),
    ("ClubService", "ClubError", "raises", "vee"),
]
COLORS = {"abstract": "#fde2e6", "service": "#ffe9c7", "web": "#dfe9ff", "exception": "#efe0ff", "": "#ffffff"}


def node(name, spec):
    kind, attrs, methods = spec
    fill = COLORS.get(kind, "#ffffff")
    title = f"&lt;&lt;{kind}&gt;&gt;<BR/>" if kind in ("abstract", "exception") else ""
    title_font = "<I>" + escape(name) + "</I>" if kind == "abstract" else escape(name)
    def rows(items):
        return "".join(f'<TR><TD ALIGN="LEFT" BORDER="0">{escape(i)}</TD></TR>' for i in items) or \
               '<TR><TD BORDER="0"> </TD></TR>'
    return (f'  {name} [shape=plain, label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="3" BGCOLOR="{fill}">'
            f'<TR><TD><B>{title}{title_font}</B></TD></TR>'
            f'<HR/>{rows(attrs)}<HR/>{rows(methods)}</TABLE>>];')


def build():
    lines = ["digraph PistakyBeachClub {", '  rankdir=BT; nodesep=0.35; ranksep=0.7; splines=true;',
             '  fontname="Helvetica"; node [fontname="Helvetica", fontsize=10]; edge [fontname="Helvetica", fontsize=9];',
             '  label=<<B>Pistaky Beach Club - UML class diagram</B><BR/>* = abstract member, - private, + public>; labelloc=t; fontsize=16;']
    lines += [node(n, s) for n, s in CLASSES.items()]
    lines += [f"  {c} -> {p} [arrowhead=empty];" for c, p in INHERITS]
    for a, b, label, style in OTHER:
        head = "odiamond" if style == "diamond" else "vee"
        if style == "diamond":
            lines.append(f'  {a} -> {b} [arrowhead=none, arrowtail=diamond, dir=back, label="{label}", style=solid];')
        else:
            lines.append(f'  {a} -> {b} [arrowhead={head}, style=dashed, label="{label}"];')
    lines.append("}")
    return "\n".join(lines)


def main():
    dot_path = os.path.join(OUT, "class_diagram.dot")
    with open(dot_path, "w", encoding="utf-8") as handle:
        handle.write(build())
    for fmt, extra in (("png", ["-Gdpi=130"]), ("pdf", [])):
        subprocess.run(["dot", f"-T{fmt}", *extra, dot_path, "-o",
                        os.path.join(OUT, f"class_diagram.{fmt}")], check=True)
    print("Wrote class_diagram.png and class_diagram.pdf")


if __name__ == "__main__":
    main()
