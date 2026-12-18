"""Customer orders, payment and notifications."""
from flask import Blueprint, g, jsonify, request

from db import execute, execute_count, in_clause, query_all, query_one
from security import ApiError, clean_text, deny_kitchen_staff, is_staff, json_body, login_required, to_int
from services import orders as order_service
from services import payments, pricing

bp = Blueprint("orders", __name__)

ORDER_TYPES = order_service.ORDER_TYPES


def _load(order_id, for_update=False):
    order = query_one("SELECT * FROM orders WHERE id=%s" + (" FOR UPDATE" if for_update else ""), (order_id,))
    if not order or not order_service.can_view(g.user, order):
        raise ApiError("Order not found.", 404)
    return order


@bp.post("/orders")
@login_required()
def create_order():
    """Place an order. It starts as 'pending_payment' with stock and the time slot reserved."""
    deny_kitchen_staff(g.user)
    data = json_body()
    order_type = data.get("order_type", "pickup")
    if order_type not in ORDER_TYPES:
        raise ApiError("Order type must be pickup or dine_in.")
    slot_id = data.get("slot_id")
    slot_id = to_int(slot_id, "Time slot", 1) if slot_id not in (None, "") else None
    note = clean_text(data.get("special_instructions"), 300, field="Special instructions")
    order_id = order_service.create_order(g.user["id"], data.get("items") or [], slot_id, order_type, note)
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    return jsonify({"order": order_service.order_detail(order, g.user)}), 201


@bp.get("/orders/mine")
@login_required()
def my_orders():
    deny_kitchen_staff(g.user)
    order_service.expire_stale_orders()
    return jsonify({"orders": order_service.orders_for_user(g.user["id"])})


@bp.get("/orders/<int:order_id>")
@login_required()
def get_order(order_id):
    order_service.expire_stale_orders()
    return jsonify({"order": order_service.order_detail(_load(order_id), g.user)})


@bp.post("/orders/<int:order_id>/pay")
@login_required()
def pay_order(order_id):
    """Pay a normal (non-group) order. A failed attempt keeps the order and cart so the customer can retry."""
    data = json_body()
    order = _load(order_id, for_update=True)
    if order["user_id"] != g.user["id"]:
        raise ApiError("Only the person who placed the order can pay for it.", 403)
    if order["group_id"]:
        raise ApiError("This is a group order. Pay your share from the group page.", 409)
    if order["status"] == "cancelled":
        raise ApiError("This order was cancelled (payment time limit). Please place it again.", 409)
    if order["status"] != "pending_payment":
        raise ApiError("This order has already been paid.", 409)       # prevents double charging
    ok, payment = payments.pay(order, g.user["id"], data.get("method"), order["total"],
                               data.get("simulate", "success"))
    if ok:
        payments.release_if_fully_paid(order_id)
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    return jsonify({
        "ok": ok, "payment": payment, "order": order_service.order_detail(order, g.user),
        "message": "Payment successful. Your order was sent to the kitchen." if ok else
                   f"{payment['failure_reason']}. Your order is kept - please try again.",
    })


@bp.put("/orders/<int:order_id>")
@login_required()
def edit_order(order_id):
    """Edit a paid pre-order before the kitchen starts it: time slot, order type (pickup / dine_in) and special
    instructions. Owner only. Not for group orders. Each change is saved in the modification history."""
    deny_kitchen_staff(g.user)
    data = json_body()
    order = _load(order_id, for_update=True)
    changed = order_service.edit_order(order, g.user, data)
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    return jsonify({"ok": True, "message": order_service.EDIT_OK, "changed": changed,
                    "order": order_service.order_detail(order, g.user)})


@bp.post("/orders/<int:order_id>/cancel")
@login_required()
def cancel_order(order_id):
    """The customer cancels their own order while it is awaiting payment (nothing to refund) or paid but not yet
    started by the kitchen (the payment is refunded). An optional {"reason": "..."} is saved with the cancellation."""
    deny_kitchen_staff(g.user)
    order = _load(order_id, for_update=True)
    blocked = order_service.cancel_blocked(order, g.user)
    if blocked:
        raise ApiError(blocked[1], blocked[0])
    body = request.get_json(silent=True)
    reason = clean_text(body.get("reason") if isinstance(body, dict) else None, 200, field="Reason") or None
    result = order_service.cancel_order(order_id, "customer", reason, g.user["id"])
    refunds = result["refunds"]
    left = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    return jsonify({
        "ok": True,
        "message": order_service.CANCEL_OK if refunds else order_service.CANCEL_OK_UNPAID,
        # shown as a second message once the sandbox gateway has returned the money
        "refund_message": order_service.REFUND_OK if refunds and all(r["status"] == "success" for r in refunds) else None,
        "order": order_service.order_detail(left, g.user),
    })


# --------------------------------------------------------------------------- notifications
@bp.get("/notifications")
@login_required()
def notifications():
    sql = "SELECT id, order_id, message, is_read, created_at FROM notifications WHERE user_id=%s"
    if request.args.get("unread") in ("1", "true"):
        sql += " AND is_read=0"
    rows = query_all(sql + " ORDER BY id DESC LIMIT 50", (g.user["id"],))
    unread = query_one("SELECT COUNT(*) AS n FROM notifications WHERE user_id=%s AND is_read=0", (g.user["id"],))["n"]
    return jsonify({"notifications": [dict(r, is_read=bool(r["is_read"])) for r in rows], "unread": unread})


@bp.post("/notifications/read")
@login_required()
def mark_read():
    data = json_body()
    ids = data.get("ids")
    if ids:
        ids = [to_int(i, "id", 1) for i in ids][:100]
        execute_count(f"UPDATE notifications SET is_read=1 WHERE user_id=%s AND id IN ({in_clause(len(ids))})",
                      [g.user["id"], *ids])
    else:
        execute_count("UPDATE notifications SET is_read=1 WHERE user_id=%s", (g.user["id"],))
    return jsonify({"ok": True})
