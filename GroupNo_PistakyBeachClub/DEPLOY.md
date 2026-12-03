# Deploying Pistaky Beach Club

The app is plain Python 3 (no pip packages). Live data is stored in one SQLite file, so there is no database server to install.

## 1. Run it on your computer (VS Code, Windows / Mac / Linux)

```bash
python seed.py                 # optional: demo menu, staff, orders (OWN01 / owner-demo-123)
python main.py                 # public site  http://127.0.0.1:8000
                               # owner site   http://127.0.0.1:8000/owner/login
python main.py --owner-port 8001   # owner site ONLY at http://127.0.0.1:8001/owner/login
```

On a phone on the same Wi-Fi: run `python main.py --host 0.0.0.0` and open `http://<your PC's IP>:8000`.
(XAMPP / Apache / MySQL are not used by this project.)

## 2. Before real guests use it (checklist)

1. **Start from a clean database:** do NOT run `seed.py` on the live server (it contains demo staff with well-known PINs).
2. `python manage.py create-owner` (owner password, 8+ characters).
3. `python manage.py create-staff` once for your first **cashier**. Then sign in at `/staff/login` and add servers, tables and your real menu from the cashier screens.
4. Put real prices and stock on the Menu screen (cashier, or the owner can restock and hide drinks).
5. Serve over **HTTPS** (section 3). Set `PISTAKY_SECURE=1` and `PISTAKY_TRUST_PROXY=1`.
6. Online payment is still a **demonstration**. Before taking real card/e-wallet money, connect a real provider (PayMongo, Maya Business or GCash for Business) in `ClubService.pay_online`. Until then, use "Pay cash" only or tell guests payment is a demo.

## 3. Host it on a VPS with HTTPS (Docker + Caddy)

Any small Linux VPS works (about 1 GB RAM is enough).

```bash
# one-time, on the server (Ubuntu): install Docker, then
git clone <your GitHub repo> pistaky && cd pistaky
cp .env.example .env            # edit PUBLIC_DOMAIN and OWNER_DOMAIN
docker compose up -d --build
docker compose exec -it app python manage.py create-owner
docker compose exec -it app python manage.py create-staff     # first cashier
```

DNS: point **two** names (for example `club.yourdomain.com` and `owner.yourdomain.com`) at the server's IP with A records.
Caddy gets and renews the HTTPS certificates by itself.
The owner site is a separate address and a separate port inside Docker, so the public site does not contain the owner pages at all.
For even more privacy, uncomment the IP lines in `deploy/Caddyfile` so only your own IP can reach the owner login.

Platforms with a single public port (Render, Railway, Fly.io): run `python main.py` with `PISTAKY_HOST=0.0.0.0`, `PISTAKY_SECURE=1`, `PISTAKY_TRUST_PROXY=1`, and a **persistent disk mounted at `PISTAKY_DATA`**. The owner site then lives at `/owner` on the same address. It is still password-protected with a 1-hour idle timeout, but it is not hidden. Without a persistent disk, your orders vanish on every restart.

## 4. Backups and maintenance

```bash
python manage.py backup                              # data/backups/pistaky-YYYYMMDD-HHMMSS.db (safe while running)
docker compose exec app python manage.py backup     # when using Docker
docker compose cp app:/data/backups ./backups       # copy backups off the server
```

Schedule it daily with cron, and copy the files somewhere else (another machine or cloud storage).
Restore: stop the app, copy a backup over `data/pistaky.db`, start again.
Update: `git pull && docker compose up -d --build` (the data volume is kept).
Logs: `docker compose logs -f app`. Health check URL: `/healthz`.

## 5. Known limits (be honest with yourself)

- Python's built-in web server is fine for one venue (dozens of guests at once) but is not a high-traffic server. Caddy in front of it adds HTTPS and basic protection.
- No refunds are processed by the system: a voided paid order is flagged "refund due" and the owner refunds manually.
- Orders are saved to disk on every change, but a single server is a single point of failure. Take backups.
- No SMS/email notification yet (see suggestions in `docs/ARCHITECTURE.md`).
