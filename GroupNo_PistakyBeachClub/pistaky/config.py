"""Settings come from command-line options, then environment variables, then
safe defaults. Hosting platforms (Docker, Render, Railway, a VPS...) normally
set environment variables, so the same code runs everywhere.

    PORT / PISTAKY_PORT        public port (default 8000)
    PISTAKY_HOST               address to listen on (default 127.0.0.1; use 0.0.0.0 in Docker)
    PISTAKY_DATA               folder for the database and exports (default ./data)
    PISTAKY_STORAGE            sqlite (default for the live site) or json
    PISTAKY_OWNER_PORT         serve the owner site ONLY on this private port
    PISTAKY_OWNER_HOST         address for the private port (default 127.0.0.1)
    PISTAKY_SECURE=1           site is served over HTTPS: Secure cookies + HSTS
    PISTAKY_TRUST_PROXY=1      sit behind Caddy/nginx: trust X-Forwarded-* headers
    PISTAKY_SECRET             optional fixed secret for order tracking codes
"""

import argparse
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_OWNER = ("OWN01", "owner-demo-123")
DEMO_PINS = {"CSH01": "1234", "CSH02": "5678", "SRV01": "1111", "SRV02": "2222",
             "SRV03": "3333", "SRV04": "4444", "SRV05": "5555"}


def env(name, default=""):
    return os.environ.get(name, default)


def flag(name):
    return env(name).strip().lower() in {"1", "true", "yes", "on"}


def add_common_options(parser):
    parser.add_argument("--data", default=env("PISTAKY_DATA", os.path.join(BASE_DIR, "data")),
                        help="folder that holds the database and exports")
    parser.add_argument("--storage", choices=("sqlite", "json"), default=env("PISTAKY_STORAGE", "sqlite"),
                        help="sqlite (recommended) or json files")


def server_args(argv=None):
    parser = argparse.ArgumentParser(description="Pistaky Beach Club website")
    parser.add_argument("--host", default=env("PISTAKY_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(env("PORT") or env("PISTAKY_PORT") or 8000))
    parser.add_argument("--owner-port", type=int, default=int(env("PISTAKY_OWNER_PORT") or 0) or None,
                        help="serve the owner site only on this private port")
    parser.add_argument("--owner-host", default=env("PISTAKY_OWNER_HOST", "127.0.0.1"))
    parser.add_argument("--secure-cookies", action="store_true", default=flag("PISTAKY_SECURE"),
                        help="the site is served over HTTPS")
    parser.add_argument("--trust-proxy", action="store_true", default=flag("PISTAKY_TRUST_PROXY"),
                        help="read the client address from a reverse proxy")
    add_common_options(parser)
    return parser.parse_args(argv)
