"""Start the Pistaky Beach Club website.

    python main.py                      # http://127.0.0.1:8000  (owner site at /owner/login)
    python main.py --port 9000          # another port
    python main.py --owner-port 8001    # owner site ONLY on private port 8001
    python main.py --storage json       # keep using plain JSON files

See pistaky/config.py for the environment variables used when deployed.
"""

import logging
import sys

from pistaky.config import DEMO_OWNER, DEMO_PINS, server_args
from pistaky.exceptions import DataFileError
from pistaky.service import ClubService
from pistaky.web.server import run


def launch_warnings(service, args):
    """Things a real deployment must fix before opening to the public."""
    notes = list(service.warnings)
    if service.staff.count() == 0:
        notes.append("No staff found. Run 'python seed.py' for demo data, or "
                     "'python manage.py create-owner' and add staff from the cashier screen.")
    if not service.staff.owners():
        notes.append("There is no owner account yet. Run: python manage.py create-owner")
    sample = []
    for staff in service.staff.list_all():
        if staff.record_id == DEMO_OWNER[0] and staff.check_pin(DEMO_OWNER[1]):
            notes.append("The DEMO owner password is still active. Run: python manage.py reset-pin OWN01")
        elif DEMO_PINS.get(staff.record_id) and staff.check_pin(DEMO_PINS[staff.record_id]):
            sample.append(staff.record_id)
    if sample:
        notes.append(f"Sample PINs still in use for {', '.join(sample)}. Change them on the Staff screen "
                     "(or delete the demo staff) before going live.")
    if args.host not in ("127.0.0.1", "localhost") and not args.secure_cookies:
        notes.append("Listening on a public address without PISTAKY_SECURE=1. Put HTTPS in front "
                     "(see DEPLOY.md) before real guests use it.")
    return notes


def main():
    args = server_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        service = ClubService(args.data, args.storage)
    except DataFileError as error:
        print(f"Cannot start: {error}")
        return 1
    for note in launch_warnings(service, args):
        print(f"Warning: {note}")
    try:
        run(service, args.host, args.port, args.owner_port, args.owner_host,
            args.secure_cookies, args.trust_proxy)
    except OSError as error:
        print(f"Cannot start the server on port {args.port}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
