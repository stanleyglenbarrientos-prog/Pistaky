"""Create sample data files (10+ records each) in the data/ folder.

Run:  python seed.py
Warning: this replaces existing data files with fresh sample data.
Prices are sample estimates in pesos - verify locally before real use.
"""

import glob
import os
from datetime import datetime, timedelta

from pistaky.models import Order, OrderLine
from pistaky.service import ClubService

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

MENU = [
    ("D001", "Pistaky Red Sunset", "Cocktails", 280, 40),
    ("D002", "Mango Margarita", "Cocktails", 260, 35),
    ("D003", "Blue Lagoon", "Cocktails", 250, 30),
    ("D004", "Long Island Iced Tea", "Cocktails", 320, 25),
    ("D005", "San Miguel Pale Pilsen", "Beer", 90, 120),
    ("D006", "Red Horse Stallion", "Beer", 100, 100),
    ("D007", "Tanduay Rhum Bucket", "Spirits", 450, 20),
    ("D008", "Gin Tonic", "Spirits", 210, 4),
    ("D009", "Fresh Buko Juice", "Non-alcoholic", 80, 50),
    ("D010", "Iced Tea Pitcher", "Non-alcoholic", 120, 3),
    ("D011", "Nachos Platter", "Snacks", 240, 18),
    ("D012", "Calamari Rings", "Snacks", 260, 15),
    ("D013", "Sisig Fries", "Snacks", 230, 12),
    ("D014", "Fruit Platter", "Snacks", 300, 10),
]
TABLES = [(f"T{n:02d}", seats, zone) for n, (seats, zone) in enumerate(
    [(2, "Beachfront"), (2, "Beachfront"), (4, "Beachfront"), (4, "Beachfront"),
     (4, "Poolside"), (4, "Poolside"), (6, "Poolside"), (6, "Lounge"),
     (6, "Lounge"), (8, "Lounge"), (4, "Garden"), (6, "Garden")], start=1)]
STAFF = [
    ("CSH01", "Cashier", "Maria Santos", "1234", True),
    ("CSH02", "Cashier", "Jose Ramirez", "5678", True),
    ("SRV01", "Server", "Ana Reyes", "1111", True),
    ("SRV02", "Server", "Ben Cruz", "2222", True),
    ("SRV03", "Server", "Carla Dizon", "3333", True),
    ("SRV04", "Server", "Dan Flores", "4444", True),
    ("SRV05", "Server", "Ella Gomez", "5555", False),
    # Demo owner. Change it with:  python manage.py reset-pin OWN01
    ("OWN01", "Owner", "Pistaky Owner", "owner-demo-123", False),
]
# table, server, customer, [(item, qty)], source, status, paid, method, detail, days_ago, hour
ORDERS = [
    ("T01", "SRV01", "Liam Carter", [("D001", 2), ("D011", 1)], "online", "Served", True, "Online", "GCash ending 4567 - Ref ONL-A1B2C3", 2, 19),
    ("T03", "SRV02", "Sofia Lopez", [("D002", 3)], "online", "Served", True, "Online", "Maya ending 1122 - Ref ONL-D4E5F6", 2, 20),
    ("T05", "SRV03", "Noah Kim", [("D005", 6), ("D012", 1)], "walk-in", "Served", True, "Cash", "Cash received by Maria Santos", 1, 18),
    ("T07", "SRV01", "Emma Wong", [("D004", 2), ("D013", 2)], "online", "Served", True, "Online", "Card ending 4242 - Ref ONL-778899", 1, 21),
    ("T08", "SRV04", "Oliver Tan", [("D007", 1), ("D009", 2)], "online", "Served", True, "Cash", "Cash received by Jose Ramirez", 1, 22),
    ("T02", "SRV02", "Mia Bautista", [("D003", 2)], "walk-in", "Cancelled", False, "Cash", "", 1, 20),
    ("T10", "SRV03", "Lucas Garcia", [("D001", 4), ("D014", 1)], "online", "Served", True, "Online", "GCash ending 9081 - Ref ONL-0A0B0C", 0, 17),
    ("T04", "SRV01", "Ava Mendoza", [("D006", 4), ("D011", 2)], "online", "Served", True, "Cash", "Cash received by Maria Santos", 0, 18),
    ("T06", "SRV04", "Ethan Lim", [("D002", 2), ("D012", 1)], "online", "Ready", True, "Online", "Maya ending 3344 - Ref ONL-123ABC", 0, 19),
    ("T09", "SRV02", "Isla Navarro", [("D005", 3), ("D013", 1)], "online", "Confirmed", True, "Online", "GCash ending 7788 - Ref ONL-FF00EE", 0, 19),
    ("T11", "SRV03", "Mason Uy", [("D001", 1), ("D009", 1)], "online", "Pending", False, "Cash", "", 0, 20),
    ("T12", "SRV01", "Chloe Ortiz", [("D004", 2)], "online", "Pending", False, "Online", "", 0, 20),
    ("T02", "SRV02", "Jade Villanueva", [("D003", 1), ("D014", 1)], "online", "Pending", True, "Online", "Card ending 4242 - Ref ONL-C0FFEE", 0, 21),
    ("T05", "SRV03", "Zoe Aquino", [("D004", 1), ("D012", 1)], "online", "Voided", True, "Online", "GCash ending 5566 - Ref ONL-BEEF01", 1, 21),
]


def stamp(days_ago, hour, minute=0):
    day = datetime.now() - timedelta(days=days_ago)
    return day.replace(hour=hour, minute=minute, second=0).strftime("%Y-%m-%d %H:%M:%S")


def build_history(created, status, paid, source):
    """Tracking events that match each sample order's status."""
    t = datetime.strptime(created, "%Y-%m-%d %H:%M:%S")
    at = lambda m: (t + timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")
    events = [{"at": created, "event": "Order placed", "by": ""}]
    if paid:
        events.append({"at": at(1), "event": "Payment received", "by": ""})
    steps = {"Confirmed": 3, "Ready": 9, "Served": 15}
    reached = ["Confirmed", "Ready", "Served"]
    if status in reached or status == "Voided":
        upto = reached.index(status) + 1 if status in reached else 3
        for name in reached[:upto]:
            who = "Maria Santos" if name != "Served" else ""
            events.append({"at": at(steps[name]), "event": f"Order {name.lower()}", "by": who})
    if status == "Cancelled":
        events.append({"at": at(4), "event": "Order cancelled", "by": "Maria Santos"})
    return events


def build_orders(service):
    for number, row in enumerate(ORDERS, start=1):
        (table, server, customer, picks, source, status, paid, method, detail,
         days_ago, hour) = row
        lines = []
        for item_id, qty in picks:
            item = service.menu.get(item_id)
            lines.append(OrderLine(item.record_id, item.name, item.price, qty))
        created = stamp(days_ago, hour, number)
        history = build_history(created, status, paid, source)
        extra = {}
        if status == "Voided":
            history.append({"at": stamp(days_ago, hour, number + 20),
                            "event": "Order voided: guest left before drinks arrived. Refund due to the guest.",
                            "by": "Pistaky Owner"})
            extra = {"void_reason": "guest left before drinks arrived", "voided_by": "Pistaky Owner",
                     "voided_at": stamp(days_ago, hour, number + 20)}
        order = Order(f"O{number:03d}", table, server, customer, lines, source,
                      status=status, paid=paid, payment_method=method,
                      payment_detail=detail, created_at=created,
                      history=history, **extra)
        service.orders.add(order)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    for old in (glob.glob(os.path.join(DATA_DIR, "*.json")) + glob.glob(os.path.join(DATA_DIR, "pistaky.db*"))):
        os.remove(old)
    service = ClubService(DATA_DIR)
    for item_id, name, category, price, stock in MENU:
        service.menu.create({"id": item_id, "name": name, "category": category,
                             "price": price, "stock": stock, "low_stock_level": 5,
                             "available": True})
    for table_id, seats, zone in TABLES:
        service.tables.create({"id": table_id, "seats": seats, "zone": zone})
    for staff_id, role, name, pin, on_duty in STAFF:
        service.staff.create({"id": staff_id, "role": role, "name": name,
                              "pin": pin, "on_duty": on_duty})
    build_orders(service)
    print(f"Sample data written to {DATA_DIR}")


if __name__ == "__main__":
    main()
