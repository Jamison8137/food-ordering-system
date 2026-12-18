"""Cart & price calculation, customizations, stock checks and the automated
end-of-day discount engine (Unique Function 3)."""
import json
from decimal import Decimal, ROUND_HALF_UP

import timeutil
from db import execute, execute_count, in_clause, query_all, query_one
from security import ApiError, clean_text, to_int

CENT = Decimal("0.01")
SPICE_LEVELS = ("Mild", "Medium", "Hot", "Extra Hot")
MAX_QTY = 20
MAX_LINES = 50
# Extras are food add-ons (egg, cheese, chicken...), so only these categories can take them.
EXTRAS_CATEGORIES = ("Mains", "Side Dishes")


def D(value):
    return value if isinstance(value, Decimal) else Decimal(str(value if value is not None else 0))


def money(value):
    return D(value).quantize(CENT, ROUND_HALF_UP)


def cents(value):
    return int((money(value) * 100).to_integral_value())


# --------------------------------------------------------------------------- discounts
def auto_discount_pct(now=None):
    """Highest percentage among the rules that are active right now (time window or manager 'force on')."""
    now = now or timeutil.now()
    hhmm = now.strftime("%H:%M")
    best = Decimal("0")
    for rule in query_all("SELECT * FROM discount_rules WHERE is_active=1"):
        if rule["force_on"] or (rule["start_time"] <= hhmm < rule["end_time"]):
            best = max(best, D(rule["discount_pct"]))
    return best


def current_discount_pct(item, auto_pct):
    """Only perishable items are discounted. A manager override on the item beats the automatic rule."""
    if not item["is_perishable"]:
        return Decimal("0")
    if item["manual_discount_pct"] is not None:
        return D(item["manual_discount_pct"])
    return auto_pct


def apply_discount(price, pct):
    return money(D(price) * (Decimal("100") - D(pct)) / Decimal("100"))


# --------------------------------------------------------------------------- availability
def availability(item):
    """(is_orderable, label)"""
    if not item["is_available"] or item["stock_qty"] <= 0:
        return False, "Sold out"
    return True, "In stock"


# --------------------------------------------------------------------------- customization
def customization_text(custom, extras_by_id=None):
    parts = []
    if custom.get("spice"):
        parts.append(f"Spice: {custom['spice']}")
    for eid in custom.get("extra_ids", []):
        if extras_by_id and eid in extras_by_id:
            parts.append(f"+ {extras_by_id[eid]['name']}")
    if custom.get("note"):
        parts.append(f"Note: {custom['note']}")
    return " · ".join(parts)


def normalize_raw_line(raw, internal=False):
    """Validate one cart line coming from the browser."""
    if not isinstance(raw, dict):
        raise ApiError("Invalid cart line.")
    custom = raw.get("customization") or {}
    if not isinstance(custom, dict):
        raise ApiError("Invalid customization.")
    spice = custom.get("spice") or None
    if spice is not None and spice not in SPICE_LEVELS:
        raise ApiError("Invalid spice level.")
    extra_ids = custom.get("extra_ids") or []
    if not isinstance(extra_ids, list):
        raise ApiError("Invalid extras.")
    line = {
        "menu_item_id": to_int(raw.get("menu_item_id"), "Item", 1),
        "quantity": to_int(raw.get("quantity", 1), "Quantity", 1, MAX_QTY),
        "customization": {
            "spice": spice,
            "extra_ids": sorted({to_int(x, "Extra", 1) for x in extra_ids}),
            "note": clean_text(custom.get("note"), 200, field="Note"),
        },
        "ref": None, "added_by": None,
    }
    if internal:                      # set by the server only (group orders)
        line["ref"], line["added_by"] = raw.get("ref"), raw.get("added_by")
    return line


# --------------------------------------------------------------------------- cart pricing
def price_cart(raw_lines, lock=False, internal=False):
    """Price a list of cart lines. Never changes data. With lock=True the menu rows are
    locked (SELECT ... FOR UPDATE) so the caller can safely reserve stock afterwards."""
    raw_lines = raw_lines or []
    if len(raw_lines) > MAX_LINES:
        raise ApiError("Too many different items in one order.")
    lines_in = [normalize_raw_line(r, internal) for r in raw_lines]
    result = {"lines": [], "subtotal": 0.0, "discount_total": 0.0, "total": 0.0, "errors": []}
    if not lines_in:
        return result

    ids = sorted({ln["menu_item_id"] for ln in lines_in})
    sql = (f"SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c ON c.id = m.category_id "
           f"WHERE m.is_deleted=0 AND m.id IN ({in_clause(len(ids))}) ORDER BY m.id")
    items = {r["id"]: r for r in query_all(sql + (" FOR UPDATE" if lock else ""), ids)}
    extras = {r["id"]: r for r in query_all("SELECT * FROM extras WHERE is_active=1")}
    auto = auto_discount_pct()

    # stock check on the combined quantity per item
    demand = {}
    for ln in lines_in:
        demand[ln["menu_item_id"]] = demand.get(ln["menu_item_id"], 0) + ln["quantity"]
    problems = {}
    for iid, qty in demand.items():
        item = items.get(iid)
        if not item:
            problems[iid] = "This item is no longer on the menu."
        elif not availability(item)[0]:
            problems[iid] = f"{item['name']} is sold out."
        elif qty > item["stock_qty"]:
            problems[iid] = f"Only {item['stock_qty']} x {item['name']} left."
    for iid, msg in problems.items():
        result["errors"].append({"menu_item_id": iid, "message": msg})

    subtotal = discount = total = Decimal("0")
    for ln in lines_in:
        item = items.get(ln["menu_item_id"])
        if not item:
            continue
        custom = ln["customization"]
        if custom["spice"] and not item["has_spice_option"]:
            raise ApiError(f"{item['name']} has no spice option.")
        chosen = []
        if custom["extra_ids"] and item["category_name"] not in EXTRAS_CATEGORIES:
            raise ApiError(f"{item['name']} cannot have extras.")
        for eid in custom["extra_ids"]:
            if eid not in extras:
                raise ApiError("One of the selected extras is not available.")
            chosen.append(extras[eid])
        extras_total = sum((D(e["price"]) for e in chosen), Decimal("0"))
        pct = current_discount_pct(item, auto)
        base = money(item["price"])
        final = apply_discount(base, pct)
        qty = ln["quantity"]
        line_sub = (base + extras_total) * qty
        line_tot = (final + extras_total) * qty
        subtotal += line_sub
        total += line_tot
        result["lines"].append({
            "ref": ln["ref"], "added_by": ln["added_by"],
            "menu_item_id": item["id"], "name": item["name"], "quantity": qty,
            "unit_price": float(base), "discount_pct": float(pct), "unit_final": float(final),
            "extras": [{"id": e["id"], "name": e["name"], "price": float(e["price"])} for e in chosen],
            "extras_total": float(extras_total),
            "line_subtotal": float(money(line_sub)), "line_total": float(money(line_tot)),
            "customization": custom, "customization_text": customization_text(custom, extras),
            "error": problems.get(item["id"]),
        })
    discount = subtotal - total
    result.update(subtotal=float(money(subtotal)), discount_total=float(money(discount)),
                  total=float(money(total)))
    return result


# --------------------------------------------------------------------------- stock movements
def take_stock(menu_item_id, qty, now):
    changed = execute_count(
        "UPDATE menu_items SET stock_qty = stock_qty - %s, updated_at=%s "
        "WHERE id=%s AND stock_qty >= %s", (qty, now, menu_item_id, qty))
    if not changed:
        raise ApiError("An item in your order just sold out. Please review your cart.", 409)
    _use_inventory(menu_item_id, qty, -1)


def _use_inventory(menu_item_id, qty, direction):
    """Module 2 link: a menu item made from an inventory item uses `usage_per_item` of it per portion sold.
    direction -1 takes it off the shelf, +1 puts it back (cancelled order). Never goes below zero."""
    link = query_one("SELECT i.id, i.usage_per_item FROM menu_item_inventory l "
                     "JOIN inventory_items i ON i.id = l.inventory_item_id WHERE l.menu_item_id=%s", (menu_item_id,))
    if not link or D(link["usage_per_item"]) <= 0:
        return
    amount = D(link["usage_per_item"]) * qty
    if direction < 0:
        execute("UPDATE inventory_items SET quantity = CASE WHEN quantity >= %s THEN quantity - %s ELSE 0 END, "
                "updated_at=%s WHERE id=%s", (amount, amount, timeutil.now(), link["id"]))
    else:
        execute("UPDATE inventory_items SET quantity = quantity + %s, updated_at=%s WHERE id=%s",
                (amount, timeutil.now(), link["id"]))


def return_stock(menu_item_id, qty, now):
    execute_count("UPDATE menu_items SET stock_qty = stock_qty + %s, updated_at=%s WHERE id=%s",
                  (qty, now, menu_item_id))
    _use_inventory(menu_item_id, qty, +1)


def public_item(row, auto_pct, staff_view=False):
    pct = current_discount_pct(row, auto_pct)
    ok, label = availability(row)
    out = {
        "id": row["id"], "category_id": row["category_id"], "category_name": row.get("category_name"),
        "allows_extras": row.get("category_name") in EXTRAS_CATEGORIES,
        "name": row["name"], "description": row["description"], "image_url": row["image_url"],
        "price": float(money(row["price"])), "discount_pct": float(pct),
        "final_price": float(apply_discount(row["price"], pct)),
        "is_perishable": bool(row["is_perishable"]), "is_vegetarian": bool(row["is_vegetarian"]),
        "is_halal": bool(row["is_halal"]), "is_gluten_free": bool(row["is_gluten_free"]),
        "has_spice_option": bool(row["has_spice_option"]), "allergens": row["allergens"],
        "orderable": ok, "availability": label,
        "left": row["stock_qty"] if 0 < row["stock_qty"] <= row["low_stock_threshold"] else None,
    }
    if staff_view:
        out.update(is_available=bool(row["is_available"]), stock_qty=row["stock_qty"],
                   low_stock_threshold=row["low_stock_threshold"],
                   manual_discount_pct=None if row["manual_discount_pct"] is None
                   else float(row["manual_discount_pct"]),
                   low_stock=row["stock_qty"] <= row["low_stock_threshold"])
    return out


def load_extras(only_active=True):
    sql = "SELECT * FROM extras" + (" WHERE is_active=1" if only_active else "") + " ORDER BY name"
    return [{"id": r["id"], "name": r["name"], "price": float(r["price"]),
             "is_active": bool(r["is_active"])} for r in query_all(sql)]


def parse_customization(text):
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}
