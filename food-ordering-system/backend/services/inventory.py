"""Module 2 Inventory Tracking: inventory items (Add / View / Update / Delete) with low-stock and expiry warnings.

Inventory items are the raw stock (chicken, rice, milk). A menu item can be linked to one inventory item
(table menu_item_inventory). When such a menu item is ordered, `usage_per_item` is taken off the inventory quantity
(see pricing.take_stock). The menu item's own stock_qty and the end-of-day discount keep working as before."""
from datetime import timedelta

import timeutil
from db import execute, in_clause, query_all, query_one
from security import ApiError, check_date, clean_text, to_bool, to_decimal
from services import pricing

UNITS = ("kg", "g", "litre", "ml", "pcs", "pack", "bottle", "box")
EXPIRY_WARN_DAYS = 3                                  # "expires soon" window


def _alert(row):
    """Warning flags for one inventory row: expired / expires_soon / out / low."""
    flags, today = [], timeutil.today()
    if row["expiry_date"]:
        if row["expiry_date"] < today:
            flags.append("expired")
        elif row["expiry_date"] <= today + timedelta(days=EXPIRY_WARN_DAYS):
            flags.append("expires_soon")
    if pricing.D(row["quantity"]) <= 0:
        flags.append("out")
    elif pricing.D(row["quantity"]) <= pricing.D(row["reorder_level"]):
        flags.append("low")
    return flags


def _row(r, menu_items):
    return {"id": r["id"], "name": r["name"], "category": r["category"], "quantity": float(r["quantity"]),
            "unit": r["unit"], "reorder_level": float(r["reorder_level"]),
            "received_date": r["received_date"].isoformat(),
            "expiry_date": r["expiry_date"].isoformat() if r["expiry_date"] else None,
            "is_perishable": bool(r["is_perishable"]), "usage_per_item": float(r["usage_per_item"]),
            "alerts": _alert(r), "menu_items": menu_items.get(r["id"], []), "updated_at": r["updated_at"]}


def _links():
    out = {}
    for l in query_all("SELECT l.inventory_item_id, m.id, m.name FROM menu_item_inventory l "
                       "JOIN menu_items m ON m.id = l.menu_item_id WHERE m.is_deleted=0 ORDER BY m.name"):
        out.setdefault(l["inventory_item_id"], []).append({"id": l["id"], "name": l["name"]})
    return out


def list_items(q=None, category=None, alert=None):
    """Search by name, filter by category or by warning (low | expiring | expired)."""
    q = clean_text(q, 50, field="Search text")
    where, args = [], []
    if q:
        where.append("name LIKE %s")
        args.append(f"%{q}%")
    if category:
        where.append("category = %s")
        args.append(clean_text(category, 60))
    sql = "SELECT * FROM inventory_items" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY name"
    links = _links()
    rows = [_row(r, links) for r in query_all(sql, args)]
    wanted = {"low": ("low", "out"), "expiring": ("expires_soon",), "expired": ("expired",)}
    if alert:
        if alert not in wanted:
            raise ApiError("Alert filter must be low, expiring or expired.")
        rows = [r for r in rows if any(a in wanted[alert] for a in r["alerts"])]
    return rows


def summary():
    """Counts for the warning banner, and the items needing attention (also used by the dashboard)."""
    rows = list_items()
    need = [r for r in rows if r["alerts"]]
    return {"low": sum(1 for r in rows if {"low", "out"} & set(r["alerts"])),
            "expiring": sum(1 for r in rows if "expires_soon" in r["alerts"]),
            "expired": sum(1 for r in rows if "expired" in r["alerts"]), "attention": need}


def get(item_id):
    r = query_one("SELECT * FROM inventory_items WHERE id=%s", (item_id,))
    if not r:
        raise ApiError("Inventory item not found.", 404)
    return _row(r, _links())


def _validate(data, item_id=None):
    name = clean_text(data.get("name"), 100, True, "Item name")
    category = clean_text(data.get("category"), 60, True, "Category")
    unit = data.get("unit")
    if unit not in UNITS:
        raise ApiError("Unit must be one of: " + ", ".join(UNITS) + ".")
    quantity = to_decimal(data.get("quantity"), "Quantity", 0, 999999)
    reorder = to_decimal(data.get("reorder_level", 0), "Reorder level", 0, 999999)
    usage = to_decimal(data.get("usage_per_item", 0), "Usage per item sold", 0, 9999)
    if not data.get("received_date"):
        raise ApiError("Received date is required.")
    received = check_date(data["received_date"], "Received date")
    if received > timeutil.today():
        raise ApiError("Received date cannot be in the future.")
    perishable = to_bool(data.get("is_perishable", False))
    expiry = None
    if data.get("expiry_date"):
        expiry = check_date(data["expiry_date"], "Expiry date")
        if expiry < received:
            raise ApiError("Expiry date cannot be before the received date.")
    elif perishable:
        raise ApiError("A perishable item needs an expiry date.")
    clash = query_one("SELECT id FROM inventory_items WHERE LOWER(name)=LOWER(%s)", (name,))
    if clash and clash["id"] != item_id:
        raise ApiError("An inventory item with this name already exists.", 409)
    return dict(name=name, category=category, unit=unit, quantity=quantity, reorder_level=reorder,
                usage_per_item=usage, received_date=received, expiry_date=expiry, is_perishable=int(perishable))


def _set_links(item_id, menu_item_ids):
    """Replace the menu items made from this inventory item. A menu item can use only one inventory item."""
    if menu_item_ids is None:
        return
    if not isinstance(menu_item_ids, list):
        raise ApiError("Menu items must be a list.")
    ids = sorted({int(i) for i in menu_item_ids if isinstance(i, int) and not isinstance(i, bool)})
    if len(ids) != len(menu_item_ids):
        raise ApiError("Menu items must be a list of numbers without repeats.")
    if ids:
        found = query_all(f"SELECT id, name FROM menu_items WHERE is_deleted=0 AND id IN ({in_clause(len(ids))})", ids)
        if len(found) != len(ids):
            raise ApiError("One of the chosen menu items does not exist.", 404)
        taken = query_all(f"SELECT m.name, i.name AS inv FROM menu_item_inventory l JOIN menu_items m ON m.id=l.menu_item_id "
                          f"JOIN inventory_items i ON i.id=l.inventory_item_id WHERE l.menu_item_id IN "
                          f"({in_clause(len(ids))}) AND l.inventory_item_id <> %s", [*ids, item_id])
        if taken:
            raise ApiError(f"'{taken[0]['name']}' is already linked to inventory item '{taken[0]['inv']}'.", 409)
    execute("DELETE FROM menu_item_inventory WHERE inventory_item_id=%s", (item_id,))
    for mid in ids:
        execute("INSERT INTO menu_item_inventory (menu_item_id, inventory_item_id) VALUES (%s,%s)", (mid, item_id))


def create(data):
    f = _validate(data)
    now = timeutil.now()
    item_id = execute("INSERT INTO inventory_items (name, category, quantity, unit, reorder_level, received_date, "
                      "expiry_date, is_perishable, usage_per_item, created_at, updated_at) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (f["name"], f["category"], f["quantity"], f["unit"], f["reorder_level"], f["received_date"],
                       f["expiry_date"], f["is_perishable"], f["usage_per_item"], now, now))
    _set_links(item_id, data.get("menu_item_ids"))
    return get(item_id)


def update(item_id, data):
    get(item_id)
    f = _validate(data, item_id)
    execute("UPDATE inventory_items SET name=%s, category=%s, quantity=%s, unit=%s, reorder_level=%s, received_date=%s, "
            "expiry_date=%s, is_perishable=%s, usage_per_item=%s, updated_at=%s WHERE id=%s",
            (f["name"], f["category"], f["quantity"], f["unit"], f["reorder_level"], f["received_date"],
             f["expiry_date"], f["is_perishable"], f["usage_per_item"], timeutil.now(), item_id))
    _set_links(item_id, data.get("menu_item_ids"))
    return get(item_id)


def delete(item_id):
    item = get(item_id)
    if item["menu_items"]:
        names = ", ".join(m["name"] for m in item["menu_items"])
        raise ApiError(f"'{item['name']}' is still used by: {names}. Unlink those menu items first.", 409)
    execute("DELETE FROM inventory_items WHERE id=%s", (item_id,))
    return item
