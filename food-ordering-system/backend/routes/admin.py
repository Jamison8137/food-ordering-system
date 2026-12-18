"""Manager tools: menu & inventory, categories, extras, discount rules, settings, staff accounts,
image upload, dashboard and sales reports. Every route here is restricted to the 'manager' role."""
import os
import uuid

from flask import Blueprint, Response, g, jsonify, request

import timeutil
from config import Config
from db import execute, execute_count, query_all, query_one
from security import (ApiError, LEVEL, check_date, check_hhmm, check_password_rules, clean_email, clean_text,
                      hash_password, json_body, login_required, to_bool, to_decimal, to_int)
from services import accounts, inventory, pricing, reports, slots
from services.settings import get_settings, update_settings

bp = Blueprint("admin", __name__)


# =========================================================================== menu items
def _category_exists(category_id):
    if not query_one("SELECT id FROM categories WHERE id=%s", (category_id,)):
        raise ApiError("Please choose a valid category.")


def _image_ok(value):
    value = clean_text(value, 255, field="Image URL")
    allowed = ("/uploads/", "/images/", "http://", "https://")       # uploaded photos, bundled photos, web links
    if value and not value.startswith(allowed):
        raise ApiError("Image URL must start with http://, https://, /uploads/ or /images/.")
    if value and ".." in value:
        raise ApiError("Image URL cannot contain '..'.")
    return value or None


def _menu_fields(data, creating):
    """Validate the editable menu fields. Returns {column: value} for the columns that were supplied."""
    out = {}

    def present(key):
        return key in data

    if creating or present("name"):
        out["name"] = clean_text(data.get("name"), 120, True, "Item name")
    if creating or present("category_id"):
        out["category_id"] = to_int(data.get("category_id"), "Category", 1)
        _category_exists(out["category_id"])
    if creating or present("price"):
        out["price"] = to_decimal(data.get("price"), "Price", pricing.D("0.01"), 9999)
    if present("description"):
        out["description"] = clean_text(data.get("description"), 500, field="Description") or None
    if present("image_url"):
        out["image_url"] = _image_ok(data.get("image_url"))
    if present("allergens"):
        out["allergens"] = clean_text(data.get("allergens"), 255, field="Allergens") or None
    for flag in ("is_available", "is_perishable", "is_vegetarian", "is_halal", "is_gluten_free", "has_spice_option"):
        if present(flag):
            out[flag] = to_bool(data.get(flag))
    if present("stock_qty"):
        out["stock_qty"] = to_int(data.get("stock_qty"), "Stock", 0, 99999)
    if present("low_stock_threshold"):
        out["low_stock_threshold"] = to_int(data.get("low_stock_threshold"), "Low-stock level", 0, 9999)
    if present("manual_discount_pct"):
        v = data.get("manual_discount_pct")
        out["manual_discount_pct"] = None if v in (None, "") else to_decimal(v, "Discount %", 0, 90)
    return out


def _admin_item(item_id):
    row = query_one("SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c ON c.id=m.category_id "
                    "WHERE m.id=%s AND m.is_deleted=0", (item_id,))
    if not row:
        raise ApiError("Item not found.", 404)
    return pricing.public_item(row, pricing.auto_discount_pct(), staff_view=True)


@bp.get("/admin/menu")
@login_required("manager")
def admin_menu():
    rows = query_all("SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c ON c.id=m.category_id "
                     "WHERE m.is_deleted=0 ORDER BY c.sort_order, m.name")
    auto = pricing.auto_discount_pct()
    return jsonify({"items": [pricing.public_item(r, auto, staff_view=True) for r in rows],
                    "auto_discount_pct": float(auto)})


@bp.post("/admin/menu")
@login_required("manager")
def create_item():
    fields = _menu_fields(json_body(), creating=True)
    now = timeutil.now()
    fields.setdefault("is_available", 1)
    fields.setdefault("stock_qty", 0)
    fields.update(created_at=now, updated_at=now)
    cols = list(fields)
    item_id = execute(f"INSERT INTO menu_items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                      [fields[c] for c in cols])
    return jsonify({"item": _admin_item(item_id)}), 201


@bp.put("/admin/menu/<int:item_id>")
@login_required("manager")
def update_item(item_id):
    _admin_item(item_id)
    fields = _menu_fields(json_body(), creating=False)
    if fields:
        fields["updated_at"] = timeutil.now()
        sets = ", ".join(f"{c}=%s" for c in fields)               # column names come from the whitelist above
        execute(f"UPDATE menu_items SET {sets} WHERE id=%s", [*fields.values(), item_id])
    return jsonify({"item": _admin_item(item_id)})


@bp.delete("/admin/menu/<int:item_id>")
@login_required("manager")
def delete_item(item_id):
    """Soft delete: the item disappears from the menu but old orders keep their history."""
    _admin_item(item_id)
    execute("UPDATE menu_items SET is_deleted=1, is_available=0, updated_at=%s WHERE id=%s", (timeutil.now(), item_id))
    return jsonify({"ok": True})


@bp.patch("/admin/menu/<int:item_id>/availability")
@login_required("manager")
def toggle_availability(item_id):
    """Quick In Stock / Sold Out switch."""
    _admin_item(item_id)
    execute("UPDATE menu_items SET is_available=%s, updated_at=%s WHERE id=%s",
            (to_bool(json_body().get("is_available")), timeutil.now(), item_id))
    return jsonify({"item": _admin_item(item_id)})


@bp.patch("/admin/menu/<int:item_id>/stock")
@login_required("manager")
def adjust_stock(item_id):
    """Set an exact stock level ({stock_qty}) or add/remove units ({delta})."""
    item = _admin_item(item_id)
    data = json_body()
    if "stock_qty" in data:
        qty = to_int(data["stock_qty"], "Stock", 0, 99999)
    else:
        qty = item["stock_qty"] + to_int(data.get("delta"), "Change", -99999, 99999)
        if qty < 0:
            raise ApiError("Stock cannot go below zero.")
    execute("UPDATE menu_items SET stock_qty=%s, updated_at=%s WHERE id=%s", (qty, timeutil.now(), item_id))
    return jsonify({"item": _admin_item(item_id)})


@bp.put("/admin/menu/<int:item_id>/discount")
@login_required("manager")
def set_item_discount(item_id):
    """Manager override for one perishable item. null = follow the automatic end-of-day rules."""
    _admin_item(item_id)
    v = json_body().get("discount_pct")
    pct = None if v in (None, "") else to_decimal(v, "Discount %", 0, 90)
    execute("UPDATE menu_items SET manual_discount_pct=%s, updated_at=%s WHERE id=%s", (pct, timeutil.now(), item_id))
    return jsonify({"item": _admin_item(item_id)})


# =========================================================================== image upload
def _image_type(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


@bp.post("/admin/upload")
@login_required("manager")
def upload_image():
    file = request.files.get("image")
    if not file or not file.filename:
        raise ApiError("Please choose an image file.")
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in Config.ALLOWED_IMAGE_EXT:
        raise ApiError("Only PNG, JPG, WEBP or GIF images are allowed.")
    data = file.read(Config.MAX_CONTENT_LENGTH + 1)
    if len(data) > Config.MAX_CONTENT_LENGTH:
        raise ApiError("Image must be 2 MB or smaller.", 413)
    kind = _image_type(data[:16])                       # check the real content, not just the file name
    if not kind:
        raise ApiError("That file is not a valid image.")
    os.makedirs(Config.UPLOAD_DIR, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{kind}"
    with open(os.path.join(Config.UPLOAD_DIR, name), "wb") as fh:
        fh.write(data)
    return jsonify({"url": f"/uploads/{name}"}), 201


# =========================================================================== categories & extras
@bp.post("/admin/categories")
@login_required("manager")
def create_category():
    data = json_body()
    name = clean_text(data.get("name"), 60, True, "Category name")
    if query_one("SELECT id FROM categories WHERE name=%s", (name,)):
        raise ApiError("That category already exists.", 409)
    cid = execute("INSERT INTO categories (name, sort_order) VALUES (%s,%s)",
                  (name, to_int(data.get("sort_order", 99), "Sort order", 0, 999)))
    return jsonify({"category": query_one("SELECT * FROM categories WHERE id=%s", (cid,))}), 201


@bp.put("/admin/categories/<int:cid>")
@login_required("manager")
def update_category(cid):
    row = query_one("SELECT * FROM categories WHERE id=%s", (cid,))
    if not row:
        raise ApiError("Category not found.", 404)
    data = json_body()
    name = clean_text(data.get("name", row["name"]), 60, True, "Category name")
    clash = query_one("SELECT id FROM categories WHERE name=%s AND id<>%s", (name, cid))
    if clash:
        raise ApiError("That category already exists.", 409)
    execute("UPDATE categories SET name=%s, sort_order=%s WHERE id=%s",
            (name, to_int(data.get("sort_order", row["sort_order"]), "Sort order", 0, 999), cid))
    return jsonify({"category": query_one("SELECT * FROM categories WHERE id=%s", (cid,))})


@bp.delete("/admin/categories/<int:cid>")
@login_required("manager")
def delete_category(cid):
    if query_one("SELECT id FROM menu_items WHERE category_id=%s AND is_deleted=0", (cid,)):
        raise ApiError("Move or delete the items in this category first.", 409)
    if query_one("SELECT id FROM menu_items WHERE category_id=%s", (cid,)):
        raise ApiError("This category is used by past orders and cannot be deleted.", 409)
    execute_count("DELETE FROM categories WHERE id=%s", (cid,))
    return jsonify({"ok": True})


@bp.get("/admin/extras")
@login_required("manager")
def list_extras():
    return jsonify({"extras": pricing.load_extras(only_active=False)})


@bp.post("/admin/extras")
@login_required("manager")
def create_extra():
    data = json_body()
    name = clean_text(data.get("name"), 60, True, "Extra name")
    if query_one("SELECT id FROM extras WHERE name=%s", (name,)):
        raise ApiError("That extra already exists.", 409)
    execute("INSERT INTO extras (name, price, is_active) VALUES (%s,%s,1)",
            (name, to_decimal(data.get("price", 0), "Price", 0, 999)))
    return jsonify({"extras": pricing.load_extras(only_active=False)}), 201


@bp.put("/admin/extras/<int:eid>")
@login_required("manager")
def update_extra(eid):
    row = query_one("SELECT * FROM extras WHERE id=%s", (eid,))
    if not row:
        raise ApiError("Extra not found.", 404)
    data = json_body()
    name = clean_text(data.get("name", row["name"]), 60, True, "Extra name")
    if query_one("SELECT id FROM extras WHERE name=%s AND id<>%s", (name, eid)):
        raise ApiError("That extra already exists.", 409)
    execute("UPDATE extras SET name=%s, price=%s, is_active=%s WHERE id=%s",
            (name, to_decimal(data.get("price", row["price"]), "Price", 0, 999),
             to_bool(data.get("is_active", row["is_active"])), eid))
    return jsonify({"extras": pricing.load_extras(only_active=False)})


@bp.delete("/admin/extras/<int:eid>")
@login_required("manager")
def delete_extra(eid):
    """Really remove an extra (Hide only switches it off). Past orders keep their own copy of the wording and
    price, and a cart that still holds the extra is told it is no longer available."""
    if not query_one("SELECT id FROM extras WHERE id=%s", (eid,)):
        raise ApiError("Extra not found.", 404)
    execute_count("DELETE FROM extras WHERE id=%s", (eid,))
    return jsonify({"extras": pricing.load_extras(only_active=False)})


# =========================================================================== discount rules
def _rule_fields(data, row=None):
    row = row or {}
    start = data.get("start_time", row.get("start_time"))
    end = data.get("end_time", row.get("end_time"))
    start, end = check_hhmm(start, "Start time"), check_hhmm(end, "End time")
    if start >= end:
        raise ApiError("Start time must be earlier than end time.")
    return (clean_text(data.get("name", row.get("name")), 80, True, "Rule name"), start, end,
            to_decimal(data.get("discount_pct", row.get("discount_pct")), "Discount %", 1, 90),
            to_bool(data.get("is_active", row.get("is_active", 1))), to_bool(data.get("force_on", row.get("force_on", 0))))


def _rules():
    return [{"id": r["id"], "name": r["name"], "start_time": r["start_time"], "end_time": r["end_time"],
             "discount_pct": float(r["discount_pct"]), "is_active": bool(r["is_active"]),
             "force_on": bool(r["force_on"])} for r in query_all("SELECT * FROM discount_rules ORDER BY start_time")]


@bp.get("/admin/discount-rules")
@login_required("manager")
def list_rules():
    return jsonify({"rules": _rules(), "auto_discount_pct": float(pricing.auto_discount_pct()),
                    "now": timeutil.now()})


@bp.post("/admin/discount-rules")
@login_required("manager")
def create_rule():
    name, start, end, pct, active, force = _rule_fields(json_body())
    execute("INSERT INTO discount_rules (name, start_time, end_time, discount_pct, is_active, force_on) "
            "VALUES (%s,%s,%s,%s,%s,%s)", (name, start, end, pct, active, force))
    return jsonify({"rules": _rules()}), 201


@bp.put("/admin/discount-rules/<int:rid>")
@login_required("manager")
def update_rule(rid):
    row = query_one("SELECT * FROM discount_rules WHERE id=%s", (rid,))
    if not row:
        raise ApiError("Rule not found.", 404)
    name, start, end, pct, active, force = _rule_fields(json_body(), row)
    execute("UPDATE discount_rules SET name=%s, start_time=%s, end_time=%s, discount_pct=%s, is_active=%s, "
            "force_on=%s WHERE id=%s", (name, start, end, pct, active, force, rid))
    return jsonify({"rules": _rules()})


@bp.delete("/admin/discount-rules/<int:rid>")
@login_required("manager")
def delete_rule(rid):
    execute_count("DELETE FROM discount_rules WHERE id=%s", (rid,))
    return jsonify({"rules": _rules()})


# =========================================================================== settings & staff
@bp.get("/admin/settings")
@login_required("manager")
def read_settings():
    return jsonify({"settings": get_settings()})


@bp.put("/admin/settings")
@login_required("manager")
def write_settings():
    return jsonify({"settings": update_settings(json_body())})


def _can_manage(actor, target_role):
    """Who may create, edit or delete whom: a manager looks after kitchen staff; only the superadmin
    manages managers; nobody can touch a superadmin from here."""
    if target_role == "staff":
        return LEVEL[actor["role"]] >= LEVEL["manager"]
    if target_role == "manager":
        return actor["role"] == "superadmin"
    return False


def _user_rows():
    rows = query_all("SELECT id, name, email, role, created_at FROM users WHERE role <> 'customer' ORDER BY id")
    return [dict(r, can_manage=_can_manage(g.user, r["role"]) and r["id"] != g.user["id"],
                 is_me=r["id"] == g.user["id"]) for r in rows]


def _staff_target(uid):
    row = query_one("SELECT id, name, email, role FROM users WHERE id=%s AND role <> 'customer'", (uid,))
    if not row:
        raise ApiError("Account not found.", 404)
    if row["id"] == g.user["id"]:
        raise ApiError("You cannot change or delete your own account here. Use My account instead.", 403)
    if not _can_manage(g.user, row["role"]):
        raise ApiError("Only the superadmin can change or delete manager accounts." if row["role"] == "manager"
                       else "This account cannot be changed here.", 403)
    return row


@bp.get("/admin/users")
@login_required("manager")
def list_users():
    return jsonify({"users": _user_rows(), "can_add_manager": g.user["role"] == "superadmin"})


@bp.post("/admin/users")
@login_required("manager")
def create_staff():
    data = json_body()
    role = data.get("role", "staff")
    if role not in ("staff", "manager"):
        raise ApiError("Role must be staff or manager.")
    if not _can_manage(g.user, role):
        raise ApiError("Only the superadmin can create manager accounts.", 403)
    email = clean_email(data.get("email"))
    check_password_rules(data.get("password"))
    if query_one("SELECT id FROM users WHERE email=%s", (email,)):
        raise ApiError("An account with this email already exists.", 409)
    uid = execute("INSERT INTO users (name, email, password_hash, role, created_at) VALUES (%s,%s,%s,%s,%s)",
                  (clean_text(data.get("name"), 100, True, "Name"), email, hash_password(data["password"]), role,
                   timeutil.now()))
    return jsonify({"user": query_one("SELECT id, name, email, role FROM users WHERE id=%s", (uid,))}), 201


@bp.put("/admin/users/<int:uid>")
@login_required("manager")
def update_staff(uid):
    """Edit name, email, role or reset the password of a staff or manager account (password is optional)."""
    row = _staff_target(uid)
    data = json_body()
    name = clean_text(data.get("name", row["name"]), 100, True, "Name")
    email = clean_email(data.get("email", row["email"]))
    role = data.get("role", row["role"])
    if role not in ("staff", "manager"):
        raise ApiError("Role must be staff or manager.")
    if not _can_manage(g.user, role):
        raise ApiError("Only the superadmin can make someone a manager.", 403)
    if query_one("SELECT id FROM users WHERE email=%s AND id<>%s", (email, uid)):
        raise ApiError("An account with this email already exists.", 409)
    execute("UPDATE users SET name=%s, email=%s, role=%s WHERE id=%s", (name, email, role, uid))
    if data.get("password"):
        check_password_rules(data["password"])
        execute("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(data["password"]), uid))
    return jsonify({"users": _user_rows()})


@bp.delete("/admin/users/<int:uid>")
@login_required("manager")
def delete_staff(uid):
    """Remove a kitchen staff account (manager) or a manager account (superadmin only)."""
    row = _staff_target(uid)
    result = accounts.remove_user(uid)
    return jsonify({"users": _user_rows(), "result": result, "name": row["name"]})


# =========================================================================== dashboard & reports
@bp.get("/admin/dashboard")
@login_required("manager")
def dashboard():
    today = reports.sales_report("daily", timeutil.today())
    active = query_one("SELECT COUNT(*) AS n FROM orders WHERE status IN ('placed','preparing','ready')")["n"]
    low = [i for i in (pricing.public_item(r, pricing.D(0), staff_view=True) for r in query_all(
        "SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c ON c.id=m.category_id "
        "WHERE m.is_deleted=0 AND m.stock_qty <= m.low_stock_threshold ORDER BY m.stock_qty, m.name"))]
    return jsonify({
        "today": {k: today[k] for k in ("gross_sales", "order_count", "average_order_value", "peak_hour",
                                        "discount_given")},
        "top_items": today["top_items"][:5], "by_hour": today["by_hour"],
        "trend": reports.last_days_trend(7), "active_orders": active, "low_stock": low,
        "inventory_alerts": inventory.summary()["attention"][:6],
        "queue": slots.queue_status(), "auto_discount_pct": float(pricing.auto_discount_pct()),
    })


@bp.get("/admin/reports/sales")
@login_required("manager")
def sales_report():
    day = check_date(request.args.get("date") or timeutil.today().isoformat())
    return jsonify({"report": reports.sales_report(request.args.get("period", "daily"), day)})


@bp.get("/admin/reports/export")
@login_required("manager")
def export_report():
    day = check_date(request.args.get("date") or timeutil.today().isoformat())
    period = request.args.get("period", "daily")
    fmt = request.args.get("format", "csv")
    report = reports.sales_report(period, day)
    name = f"sales-{period}-{report['start']}"
    if fmt == "csv":
        body, mime = reports.to_csv(report), "text/csv; charset=utf-8"
    elif fmt == "pdf":
        body, mime = reports.to_pdf(report), "application/pdf"
    else:
        raise ApiError("Format must be csv or pdf.")
    return Response(body, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})
