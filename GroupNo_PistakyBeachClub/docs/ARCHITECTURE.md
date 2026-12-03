# Architecture, roles, security and test notes (v2)

## Why this stack
Kept **Python 3 + OOP** (required by the course, no dependencies to break). **SQLite** replaces MySQL: it is built into Python, transactional, and can be backed up while running. Because managers talk to the abstract `Repository`, a `MySqlRepository` or PostgreSQL class can be added later without touching business code. HTML/CSS/JS are server-rendered pages plus one small `app.js` (no frameworks). XAMPP is not needed.

## Layers
```
Browser (phone/PC, PWA)  ->  web/server.py (routes, sessions, security)  ->  web/views.py (HTML)
                                      |
                                ClubService (rules, permissions, payments, void, reports)
                                      |
                  Managers (CRUD) -> Repository (JSON file or SQLite)
```
Public port: guests, cashier, servers. Private port / sub-domain: owner site only (`WebApp(scope="private")`).

## Permissions
| Action | Guest | Server | Cashier | Owner |
|---|:-:|:-:|:-:|:-:|
| Order, pay, track own | yes | | | |
| See own assigned orders / mark served | | yes | | |
| See all orders, confirm, ready, cancel | | | yes | yes |
| Reassign server, walk-in orders, tables, staff, edit menu | | | yes | menu hide/show + restock only |
| Record cash | | | yes | yes |
| **Void any order** | | | no | **yes** |
| Today's sales / all sales / CSV | | | reports page | **yes** |
| Manage owner account | | | **never** | yes (via `manage.py`) |

## Order life cycle
`Pending -> Confirmed -> Ready -> Served`; `Cancelled` from any open state; `Voided` (owner only) from any state except Cancelled/Voided. Online orders must be paid before Confirmed. Every change is appended to the order's history (time, event, who).

## Data (collections: menu, tables, staff, orders)
`orders` rows hold: id, table_id, server_id, customer_name, source, notes, status, paid, payment_method, payment_detail, created_at, lines[], history[], void_reason, voided_by, voided_at. Order lines copy the price at ordering time.

## Security measures (all covered by tests unless noted)
- PBKDF2 hashed PINs/passwords; owner password 8+ characters; generic "wrong ID or PIN" error.
- Lockout: 5 wrong tries -> 5 minutes (per IP + ID). Idle timeout 8 h staff, 1 h owner; 12 h absolute.
- Separate cookies for staff and owner; `HttpOnly`, `SameSite` (Strict for owner), `Secure` over HTTPS. A staff session cannot open the owner site and vice versa.
- CSRF: POST must come from the same site (Origin/Referer check) + SameSite cookies.
- Guest tracking needs a per-order code (HMAC), so order numbers cannot be guessed.
- CSP (scripts only from our own files), X-Frame-Options, nosniff, Referrer-Policy, HSTS over HTTPS; all output HTML-escaped; no SQL built from user text (records are JSON rows).
- Request size limit, socket timeouts, atomic transactions, `noindex` for private pages.
- Not covered: real payment gateway security, DDoS, server hardening (use the VPS firewall; only 80/443 open).

## Tests run
74 automated tests: core rules (28), owner/void/history/tracking/sales/SQLite (23), website and security (23). Also checked by hand in a phone-sized browser: guest order -> tracking -> history, owner login, dashboard, void, sales; no horizontal scrolling on any page. **Not tested:** the Docker/Caddy files (no Docker available when this was built) and any real hosting.

## Suggested next features
1. Real payment gateway (PayMongo / Maya) with webhook confirmation.
2. Printed or on-screen kitchen/bar ticket; sound alert on new orders (basic beep exists).
3. QR code per table that opens `/order?table=T05`.
4. SMS/Messenger notice when an order is Ready.
5. Refund records, discounts/promo codes, tips.
6. Daily closing report emailed to the owner; inventory purchase log.
7. Per-staff accounts for the owner to manage from the site (today: `manage.py`).
