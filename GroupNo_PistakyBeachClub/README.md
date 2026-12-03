# Pistaky Beach Club - Online Ordering (OOP Final Project, v2)

*Sip now, sway later.*

A black, wine-red and gold website for drink ordering, built with **Python 3 standard library only** (no pip installs). Guests order from their table on their phone and pay **online or in cash**. The **cashier** runs the floor, the **servers** serve, and the **owner** has a **private site** to accept orders, void orders and read all sales.

## What is new in v2

| Request | Where |
|---|---|
| Order **history / tracking** | Guests: every order has a step-by-step timeline and a **My orders** page (saved on their own phone). Staff and owner: full history on every order, plus an all-orders history page with search by day, status and payment. |
| Works on **cellphones** | Phone-first layout (order tables become cards, big buttons), installable as an app (Add to Home Screen), friendly offline page. |
| **Ready to publish** | SQLite database, Dockerfile, Caddy HTTPS config, health check, backups, CI file. See `DEPLOY.md`. |
| **Private owner web** | `/owner/...` can run on its own private port or sub-domain; the public site does not contain those pages at all. |
| Owner sees the **same menu** | `/owner/menu` (hide/show a drink, restock). |
| Owner **accepts** and **voids** orders | Dashboard "Orders to accept"; Void works on any order, needs a reason, returns unserved stock, flags paid orders "refund due". |
| **All sales** and **today's sales**, separate | `/owner/sales` (all time, month or day, with CSV) and `/owner/today`. |
| Real-world security | Login lockout, session timeouts, CSRF origin check, strict headers, tracking codes, owner password rules. |

| Role | What they can do |
|---|---|
| **Owner** (private site) | Accept/decline orders, move them along, record cash, **void any order**, see the menu, **all sales / today's sales**, order history. Cannot be managed by anyone else. |
| **Cashier** | Sees all online orders, confirms or cancels, reassigns servers, records cash, creates walk-in orders, manages menu, tables, servers, and reads reports. **Cannot void.** |
| **Server** | Sees only their own orders and marks a ready order as served. |
| **Guest** (no sign-in) | Orders, pays, tracks with an order number + code, sees their own history. |

## Order flow

```
Customer orders  ->  pays online (GCash / Maya / card)  or  chooses cash
        |
Cashier sees it in the online queue -> Confirm (online orders must be paid first)
        |
Cashier marks Ready  ->  assigned Server marks Served  (customer tracks every step live)
```

## Setup and run

```bash
python seed.py          # optional demo data
python main.py          # http://127.0.0.1:8000   owner site: http://127.0.0.1:8000/owner/login
```

Options: `--port 9000`, `--owner-port 8001` (owner site only on that private port), `--storage json` (use plain JSON files instead of SQLite), `--host 0.0.0.0` (open to your phone on the same Wi-Fi).
The first run with SQLite imports any `data/*.json` once. Admin tasks: `python manage.py create-owner | create-staff | reset-pin ID | backup | check`.
Run the tests: `python -m unittest discover -s tests -v` (74 tests). Going live: read `DEPLOY.md`.
The page fonts load from Google Fonts when you are online and fall back to built-in serif/sans fonts offline.

### Sample sign-ins (Staff page)

| Staff ID | PIN | Role |
|---|---|---|
| OWN01 (owner site `/owner/login`) | owner-demo-123 | Owner (demo password: change it) |
| CSH01 / CSH02 | 1234 / 5678 | Cashier |
| SRV01 - SRV04 | 1111, 2222, 3333, 4444 | Server (on duty) |
| SRV05 | 5555 | Server (off duty) |

## Payments

- **Pay cash:** the order goes straight to the cashier queue. The cashier presses *Cash received* when the guest pays.
- **Pay online:** after sending the order the guest is taken to a payment page: **GCash**, **Maya** (any 11-digit number starting with 09) or **card** (demo card `4242 4242 4242 4242`). The cashier cannot confirm an online order until it is paid. Only the last 4 digits and a reference such as `ONL-A1B2C3` are saved.
- This is a **demonstration**: no real payment gateway is called and no money moves. A real system would use the provider's checkout.
- The cashier can switch an unpaid online order to cash if the guest changes their mind. Sales reports split **cash** and **online** totals.

## Features

**Customers (no sign-in):** premium menu with steppers and a live order summary; choose table, an on-duty server (or "any available") and payment method; track the order (Received, Confirmed, Ready, Served) on a page that refreshes itself; pay online later from the tracking page.

**Server** (`/server`): cards for their own orders: *Deliver now*, *On the way*, *Recently served*.

**Cashier:** dashboard with the **online order queue**, orders awaiting online payment, open orders, sales today, **server board** (on/off duty and open orders per server), and low-stock alerts; order search and filters (status, source, payment); order detail with reassign server, cash received, edit, delete with confirmation; walk-in orders; menu and stock with restock; tables; staff with PIN and duty toggle; daily or monthly reports with **CSV export** (`data/exports/`).

Stock is deducted when an order is placed and returned if the order is cancelled or deleted.

## Project structure

```
main.py                  start the website
manage.py                create owner/staff, reset PINs, backup (server admin)
Dockerfile, docker-compose.yml, deploy/Caddyfile, DEPLOY.md   publishing
seed.py                  rebuild sample data (10+ records per file)
pistaky/
  models.py              abstract Record/Staff; MenuItem, Table, Order, OrderLine, Server, Cashier
  managers.py            abstract BaseManager + Menu, Table, Staff, Order managers (CRUD, search)
  service.py             ClubService: business rules, permissions, payments, reports
  storage.py             abstract Repository + JsonRepository (file processing), CSV export
  exceptions.py          custom exception classes
  config.py              settings from options / environment variables
  web/server.py          routes, sessions, lockout, security headers (http.server)
  web/views.py           HTML pages
  web/entities.py        one config that drives the generic CRUD pages
  web/static/style.css   design
data/                    JSON data files (menu, tables, staff, orders)
tests/                   74 tests (core rules, owner/void/sales/SQLite, website + security)
docs/                    class_diagram.png / .pdf, ARCHITECTURE.md, DEMO_GUIDE.md
```

## Where each rubric item lives

| Rubric item | Where |
|---|---|
| **CRUD** | `BaseManager.create / get / search / update / delete` (`managers.py`) for menu, tables, staff and orders. Duplicate IDs raise `DuplicateIDError`. Delete asks for confirmation. Search by ID or keyword on every list. |
| **Encapsulation** | Every attribute is private (`self.__price`) behind `@property` getters/setters that validate (`models.py`). Order status and paid flag change only through `move_to()` / `mark_paid()`. PINs are hashed (PBKDF2) and the `pin` property is write-only. |
| **Abstraction** | `Record`, `Staff`, `Repository`, `BaseManager` are `abc.ABC` classes with `@abstractmethod`s. Concrete subclasses: `MenuItem`, `Table`, `Order`, `Server`, `Cashier`, `JsonRepository`, 4 managers. The web code calls only `ClubService`. |
| **Exception handling** | 9 custom exceptions under `ClubError` (including `PaymentError`). `try/except/else/finally` in `storage.py`. The web layer turns every error into a friendly message; unexpected errors give a 500 page and never crash the server. |
| **Polymorphism / inheritance (new)** | `Owner` is a third `Staff` subclass with its own permissions and password rule (`_pin_ok`); `SqliteRepository` replaces `JsonRepository` without changing any manager. |
| **File processing** | `JsonRepository` uses `with open()`; the file is auto-created if missing; a corrupt file is renamed `*.corrupt-<time>` and reset; writes are atomic; data persists after restart. CSV report export. |

## Notes

- Prices are **sample estimates in pesos**; change them from the cashier Menu screen.
- Cancelling a paid order excludes it from sales, but refunds are not modelled.
- Online payment is still a **demonstration**. Connect a real provider before taking real money (see `DEPLOY.md`).
- Voiding a paid order flags it "refund due"; the refund itself is made by hand.
- Fine for one venue behind HTTPS (Caddy); not built for high traffic.
