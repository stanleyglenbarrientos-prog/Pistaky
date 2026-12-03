"""Admin tasks for whoever runs the server (not part of the website).

    python manage.py create-owner            # make the owner account (asks for a password)
    python manage.py create-staff            # add the first cashier / servers (asks for a PIN)
    python manage.py reset-pin OWN01         # change any staff member's PIN / password
    python manage.py list-staff              # who can sign in
    python manage.py backup                  # copy the database to data/backups/
    python manage.py check                   # quick health check of the data

Add --data FOLDER / --storage sqlite|json to point at another database.
"""

import argparse
import getpass
import sys

from pistaky.config import add_common_options
from pistaky.exceptions import ClubError
from pistaky.service import ClubService
from pistaky.storage import backup_database


def ask_secret(label):
    first = getpass.getpass(f"{label}: ")
    if first != getpass.getpass("Type it again: "):
        raise ClubError("The two entries do not match.")
    return first


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pistaky administration")
    parser.add_argument("command", choices=("create-owner", "create-staff", "reset-pin", "list-staff", "backup", "check"))
    parser.add_argument("staff_id", nargs="?", help="for reset-pin")
    parser.add_argument("--password", help="avoid: visible in your shell history")
    add_common_options(parser)
    args = parser.parse_args(argv)
    try:
        service = ClubService(args.data, args.storage)
        if args.command == "create-owner":
            staff_id = (input("Owner ID [OWN01]: ").strip() or "OWN01")
            name = input("Owner full name: ").strip()
            password = args.password or ask_secret("Owner password (8+ characters)")
            owner = service.staff.create({"id": staff_id, "role": "Owner", "name": name,
                                          "pin": password, "on_duty": False})
            print(f"Owner {owner.record_id} created. Sign in at /owner/login")
        elif args.command == "create-staff":
            role = (input("Role (Cashier or Server) [Cashier]: ").strip().title() or "Cashier")
            if role not in ("Cashier", "Server"):
                raise ClubError("Role must be Cashier or Server.")
            default_id = service.staff.next_id().replace("S", "CSH" if role == "Cashier" else "SRV", 1)
            staff_id = (input(f"Staff ID [{default_id}]: ").strip() or default_id)
            name = input("Full name: ").strip()
            pin = args.password or ask_secret("PIN (4-6 digits)")
            member = service.staff.create({"id": staff_id, "role": role, "name": name,
                                           "pin": pin, "on_duty": "on" if role == "Server" else ""})
            print(f"{member.role} {member.record_id} created. Sign in at /staff/login")
        elif args.command == "reset-pin":
            if not args.staff_id:
                raise ClubError("Give the staff ID, for example: python manage.py reset-pin OWN01")
            member = service.staff.get(args.staff_id)
            secret = args.password or ask_secret(f"New {'password' if member.role == 'Owner' else 'PIN'} for {member.name}")
            service.staff.update(member.record_id, {"pin": secret})
            print(f"{member.record_id} updated.")
        elif args.command == "list-staff":
            for member in service.staff.list_all():
                print(f"{member.record_id:8} {member.role:8} {member.name}")
        elif args.command == "backup":
            if args.storage != "sqlite":
                raise ClubError("Backups use the SQLite database. For json, copy the data/ folder.")
            print("Backup saved:", backup_database(args.data))
        elif args.command == "check":
            print(f"menu {service.menu.count()}, tables {service.tables.count()}, "
                  f"staff {service.staff.count()}, orders {service.orders.count()}")
            for warning in service.warnings:
                print("Warning:", warning)
    except ClubError as error:
        print(f"Error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
