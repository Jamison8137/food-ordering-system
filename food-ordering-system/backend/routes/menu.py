"""Menu Browsing & Search, time-slot listing, queue status and live cart pricing (public endpoints)."""
from flask import Blueprint, jsonify, request

import timeutil
from db import query_all, query_one
from security import ApiError, check_date, json_body, to_int
from services import orders as order_service
from services import pricing, slots

bp = Blueprint("menu", __name__)


@bp.get("/categories")
def categories():
    rows = query_all("SELECT id, name, sort_order FROM categories ORDER BY sort_order, name")
    return jsonify({"categories": rows})


@bp.get("/extras")
def extras():
    return jsonify({"extras": pricing.load_extras(only_active=True)})


@bp.get("/menu")
def menu():
    """Filter by category, dietary preference (vegetarian / halal / gluten-free) and keyword."""
    order_service.expire_stale_orders()
    sql = ("SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c ON c.id = m.category_id "
           "WHERE m.is_deleted = 0")
    params = []
    category = request.args.get("category")
    if category:
        sql += " AND m.category_id = %s"
        params.append(to_int(category, "Category", 1))
    for arg, column in (("vegetarian", "is_vegetarian"), ("halal", "is_halal"), ("gluten_free", "is_gluten_free")):
        if request.args.get(arg) in ("1", "true"):
            sql += f" AND m.{column} = 1"
    q = (request.args.get("q") or "").strip()[:60]
    if q:
        sql += " AND (m.name LIKE %s OR m.description LIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY c.sort_order, m.name"
    auto = pricing.auto_discount_pct()
    items = [pricing.public_item(r, auto) for r in query_all(sql, params)]
    return jsonify({"items": items, "discount_active": float(auto) > 0, "auto_discount_pct": float(auto)})


@bp.get("/menu/<int:item_id>")
def menu_item(item_id):
    row = query_one("SELECT m.*, c.name AS category_name FROM menu_items m JOIN categories c "
                    "ON c.id = m.category_id WHERE m.id=%s AND m.is_deleted=0", (item_id,))
    if not row:
        raise ApiError("Item not found.", 404)
    return jsonify({"item": pricing.public_item(row, pricing.auto_discount_pct())})


@bp.get("/slots")
def list_slots():
    order_service.expire_stale_orders()
    day = check_date(request.args.get("date") or timeutil.today().isoformat())
    return jsonify({"date": day.isoformat(), "slots": slots.list_slots(day),
                    "queue": slots.queue_status(), "now": timeutil.now()})


@bp.get("/queue")
def queue():
    order_service.expire_stale_orders()
    return jsonify(slots.queue_status())


@bp.post("/cart/price")
def price_cart():
    """Real-time sub-totals, discounts and final total for the cart (no side effects)."""
    data = json_body()
    priced = pricing.price_cart(data.get("items") or [])
    for ln in priced["lines"]:
        ln.pop("added_by", None)
        ln.pop("ref", None)
    return jsonify(priced)
