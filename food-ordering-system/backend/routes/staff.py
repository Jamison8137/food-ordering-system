"""Kitchen order screen and the order status pipeline (staff and managers)."""
from flask import Blueprint, g, jsonify, request

from db import query_one
from security import ApiError, json_body, login_required
from services import orders as order_service
from services import slots

bp = Blueprint("staff", __name__)


@bp.get("/staff/orders")
@login_required("staff")
def kitchen():
    """Incoming orders, colour-coded by urgency (red = overdue, amber = due soon, green = on track)."""
    return jsonify({"orders": order_service.kitchen_orders(), "queue": slots.queue_status()})


@bp.put("/staff/orders/<int:order_id>/status")
@login_required("staff")
def update_status(order_id):
    data = json_body()
    new_status = data.get("status")
    if new_status not in order_service.STATUS_LABELS:
        raise ApiError("Unknown status.")
    # Cancelling needs a reason (the customer is told why). Other moves ignore it.
    result = order_service.change_status_by_staff(order_id, new_status, g.user, data.get("reason"))
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    out = {"order": order_service.order_summary(order)}
    if result is not None:
        out["message"] = "Order cancelled. The customer was told why" + (
            " and the payment has been refunded." if result["refunds"] else ".")
        out["refunds"] = result["refunds"]
    return jsonify(out)


@bp.get("/staff/orders/lookup")
@login_required("staff")
def lookup():
    """Find an order by number (e.g. FO261127-00012) when a customer arrives at the counter."""
    number = (request.args.get("order_no") or "").strip().upper()[:24]
    order = query_one("SELECT * FROM orders WHERE order_no=%s", (number,))
    if not order:
        raise ApiError("No order with that number.", 404)
    return jsonify({"order": order_service.order_detail(order, g.user)})
