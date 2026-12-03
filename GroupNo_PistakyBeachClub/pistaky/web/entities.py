"""Describes each manageable section once, so one set of pages and routes
can create, read, update and delete every kind of record (no repeated code)."""

from ..models import FLOOR_ROLES, MenuItem, Table


def field(name, label, kind="text", options=None, create=True, edit=True,
          required=True, hint=""):
    return {"name": name, "label": label, "kind": kind, "options": options,
            "create": create, "edit": edit, "required": required, "hint": hint}


ID_FIELD = field("id", "ID", edit=False, required=False,
                 hint="Leave blank to generate one automatically.")

ENTITIES = {
    "menu": {
        "title": "Menu and stock", "single": "menu item",
        "columns": [("record_id", "ID"), ("name", "Name"), ("category", "Category"),
                    ("price", "Price"), ("stock", "Stock"), ("available", "Available")],
        "fields": [ID_FIELD,
                   field("name", "Item name"),
                   field("category", "Category", "select", MenuItem.CATEGORIES),
                   field("price", "Price (₱)", "number"),
                   field("stock", "Stock on hand", "number"),
                   field("low_stock_level", "Low-stock warning at", "number"),
                   field("available", "Available to order", "checkbox", required=False)],
    },
    "tables": {
        "title": "Tables", "single": "table",
        "columns": [("record_id", "ID"), ("zone", "Zone"), ("seats", "Seats")],
        "fields": [ID_FIELD,
                   field("seats", "Seats", "number"),
                   field("zone", "Zone", "select", Table.ZONES)],
    },
    "staff": {
        "title": "Staff", "single": "staff member",
        "columns": [("record_id", "ID"), ("name", "Name"), ("role", "Role"),
                    ("on_duty", "On duty")],
        "fields": [ID_FIELD,
                   field("role", "Role", "select", FLOOR_ROLES, edit=False),
                   field("name", "Full name"),
                   field("pin", "PIN (4-6 digits)", "password", hint="On edit, leave blank to keep the current PIN."),
                   field("on_duty", "On duty now", "checkbox", required=False)],
    },
}

MONEY_COLUMNS = {"price", "total"}


def form_values(entity, form, mode):
    """Pick this section's fields out of a submitted form.

    Unchecked checkboxes are absent from HTML forms, so they become ''.
    A blank PIN on edit is skipped so the old PIN stays.
    """
    values = {}
    for spec in ENTITIES[entity]["fields"]:
        if not spec[mode]:
            continue
        name = spec["name"]
        if spec["kind"] == "checkbox":
            values[name] = "on" if name in form else ""
        else:
            values[name] = form.get(name, "").strip()
        if mode == "edit" and name == "pin" and not values[name]:
            del values[name]
    return values
