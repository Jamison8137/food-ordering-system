"""Order lifecycle: creation, stock reservation, status pipeline, notifications, payment release."""
import json
import uuid
from datetime import timedelta

import timeutil
from db import execute, execute_count, in_clause, query_all, query_one
from security import ApiError, clean_text, is_staff, to_int
from services import pricing, refunds, slots
from services.settings import get_settings

STATUS_LABELS = {
    "pending_payment": "Awaiting Payment", "placed": "Order Placed", "preparing": "Preparing",
    "ready": "Ready for Pickup / Serving", "completed": "Completed", "cancelled": "Cancelled",
}
PAID_STATES = ("placed", "preparing", "ready", "completed")
ACTIVE_KITCHEN = ("placed", "preparing", "ready")
ORDER_TYPES = ("pickup", "dine_in")
# The exact success messages the report asks for (the en dash is part of the text).
EDIT_OK = "Pre-order Updated \u2013 Your pre-order has been successfully updated."
CANCEL_OK = "Order Cancelled \u2013 Your order has been successfully cancelled. Your refund is being processed."
# An unpaid order has no money to give back, so it must not promise a refund.
CANCEL_OK_UNPAID = ("Order Cancelled \u2013 Your order has been successfully cancelled. "
                    "No payment was taken, so there is nothing to refund.")
REFUND_OK = refunds.REFUND_OK
CANCEL_WHO = {"customer": "Customer", "kitchen": "Kitchen", "system": "System (payment time ran out)"}
FIELD_LABELS = {"time_slot": "Time slot", "order_type": "Order type", "special_instructions": "Special instructions"}
TRANSITIONS = {                               # Order Placed -> Preparing -> Ready (-> Completed)
    "placed": ("preparing", "cancelled"),
    "preparing": ("ready", "cancelled"),
    "ready": ("completed", "cancelled"),
}


# --------------------------------------------------------------------------- notifications
def notify(user_id, order_id, message):
    execute("INSERT INTO notifications (user_id, order_id, message, is_read, created_at) "
            "VALUES (%s,%s,%s,0,%s)", (user_id, order_id, message[:255], timeutil.now()))


def participants(order):
    """Everyone who should hear about this order: the owner plus group members who owe a share."""
    ids = {order["user_id"]}
    if order["group_id"]:
        ids |= {r["user_id"] for r in query_all(
            "SELECT user_id FROM group_shares WHERE group_id=%s", (order["group_id"],))}
    return ids


# --------------------------------------------------------------------------- status pipeline
def log_status(order_id, status, user_id=None, note=None):
    execute("INSERT INTO order_status_log (order_id, status, changed_by, note, changed_at) "
            "VALUES (%s,%s,%s,%s,%s)", (order_id, status, user_id, note, timeutil.now()))


def set_status(order_id, new_status, by_user_id=None, note=None):
    """Move an order forward (placed, preparing, ready, completed). Cancelling has its own function,
    cancel_order(), because it also restores stock, records who cancelled and refunds the customer."""
    if new_status == "cancelled":
        return cancel_order(order_id, "system", note, by_user_id)
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    if not order:
        raise ApiError("Order not found.", 404)
    now = timeutil.now()
    execute("UPDATE orders SET status=%s, updated_at=%s WHERE id=%s", (new_status, now, order_id))
    log_status(order_id, new_status, by_user_id, note)

    no = order["order_no"]
    where = "pickup" if order["order_type"] == "pickup" else "serving"
    messages = {
        "placed": f"Order {no} was received and sent to the kitchen.",
        "preparing": f"Order {no} is now being prepared.",
        "ready": f"Order {no} is ready for {where}!",
        "completed": f"Order {no} is complete. Enjoy your meal!",
    }
    if new_status in messages:
        for uid in participants(order):
            notify(uid, order_id, messages[new_status])


def cancel_order(order_id, cancelled_by, reason=None, by_user_id=None, message=None):
    """The ONE place where an order gets cancelled (customer, kitchen or the payment timer).
    1. status -> cancelled (the order row is kept, never deleted)   2. stock goes back on the shelf
    3. who/why is saved in order_cancellations                       4. every paid payment is refunded
    5. the customer (and group members) are notified.
    The time slot is released automatically: slot usage is counted from live orders and this one is no longer live.
    Callers check permission and status first; this function only refuses orders that are already finished."""
    order = query_one("SELECT * FROM orders WHERE id=%s FOR UPDATE", (order_id,))
    if not order:
        raise ApiError("Order not found.", 404)
    if order["status"] not in ("pending_payment", "placed", "preparing", "ready"):
        raise ApiError(f"This order is '{STATUS_LABELS.get(order['status'])}' and can no longer be cancelled.", 409)
    now = timeutil.now()
    no = order["order_no"]
    execute("UPDATE orders SET status='cancelled', updated_at=%s WHERE id=%s", (now, order_id))
    log_status(order_id, "cancelled", by_user_id, (f"Cancelled by {cancelled_by}" + (f": {reason}" if reason else ""))[:120])
    restore_stock(order_id)
    execute("INSERT INTO order_cancellations (order_id, cancelled_by, reason, cancelled_at) VALUES (%s,%s,%s,%s)",
            (order_id, cancelled_by, reason, now))
    if order["group_id"]:
        execute("UPDATE group_orders SET status='cancelled' WHERE id=%s", (order["group_id"],))

    refund_rows = refunds.refund_order(order, cancelled_by, reason)

    if message:
        text = message
    elif cancelled_by == "kitchen":
        text = f"Order {no} was cancelled by the kitchen. Reason: {reason}."
    elif cancelled_by == "system":
        text = f"Order {no} was cancelled because payment was not completed in time."
    else:
        text = f"Order {no} was cancelled."
    if refund_rows:
        text += " Your refund is being processed."
    for uid in participants(order):
        notify(uid, order_id, text)
    for r in refund_rows:                                       # one alert per refunded payer
        notify(r["payer_id"], order_id, REFUND_OK if r["status"] == "success"
               else f"Your refund for order {no} could not be completed. The restaurant will contact you.")
    return {"refunds": refund_rows}


def restore_stock(order_id):
    now = timeutil.now()
    for it in query_all("SELECT menu_item_id, quantity FROM order_items WHERE order_id=%s", (order_id,)):
        pricing.return_stock(it["menu_item_id"], it["quantity"], now)


def expire_stale_orders():
    """Unpaid orders give back their stock and time slot after payment_hold_minutes.
    They are cancelled by 'system' and stay in the order list as Cancelled."""
    cutoff = timeutil.now() - timedelta(minutes=get_settings()["payment_hold_minutes"])
    for row in query_all("SELECT id FROM orders WHERE status='pending_payment' AND created_at < %s", (cutoff,)):
        cancel_order(row["id"], "system", "Payment was not completed in time.", None)


def change_status_by_staff(order_id, new_status, staff_user, reason=None):
    order = query_one("SELECT * FROM orders WHERE id=%s FOR UPDATE", (order_id,))
    if not order:
        raise ApiError("Order not found.", 404)
    allowed = TRANSITIONS.get(order["status"], ())
    if new_status not in allowed:
        raise ApiError(f"An order that is '{STATUS_LABELS.get(order['status'])}' cannot move to "
                       f"'{STATUS_LABELS.get(new_status, new_status)}'.", 409)
    if new_status == "cancelled":
        # The kitchen must say why: the customer reads this reason in the notification.
        reason = clean_text(reason, 200, True, "Cancellation reason")
        if len(reason) < 3:
            raise ApiError("Please give a cancellation reason of at least 3 characters.")
        return cancel_order(order_id, "kitchen", reason, staff_user["id"])
    set_status(order_id, new_status, staff_user["id"])
    return None


# --------------------------------------------------------------------------- creation
def create_order(user_id, lines, slot_id, order_type, instructions, group_id=None, internal=False):
    """Create an order in 'pending_payment'. Inside one transaction it (1) re-prices the cart with the menu
    rows locked, (2) locks and checks the time slot, (3) reserves stock."""
    expire_stale_orders()
    priced = pricing.price_cart(lines, lock=True, internal=internal)
    if not priced["lines"]:
        raise ApiError("Your cart is empty.")
    if priced["errors"]:
        raise ApiError("Some items in your cart are no longer available.", 409, errors=priced["errors"])
    slot = slots.reserve_slot(slot_id)
    if order_type == "dine_in":
        slots.check_dine_in_capacity(slot["id"])           # a dine-in order needs a free table in that slot
    now = timeutil.now()
    order_id = execute(
        "INSERT INTO orders (order_no, user_id, slot_id, group_id, order_type, status, subtotal, discount_total,"
        " total, special_instructions, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,'pending_payment',%s,%s,%s,%s,%s,%s)",
        (uuid.uuid4().hex[:24], user_id, slot["id"], group_id, order_type, priced["subtotal"],
         priced["discount_total"], priced["total"], instructions or None, now, now))
    order_no = f"FO{now:%y%m%d}-{order_id:05d}"
    execute("UPDATE orders SET order_no=%s WHERE id=%s", (order_no, order_id))
    for ln in priced["lines"]:
        execute(
            "INSERT INTO order_items (order_id, menu_item_id, added_by, item_name, quantity, unit_price, discount_pct,"
            " extras_total, line_total, customization) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (order_id, ln["menu_item_id"], ln["added_by"], ln["name"], ln["quantity"], ln["unit_price"],
             ln["discount_pct"], ln["extras_total"], ln["line_total"],
             json.dumps({**ln["customization"], "text": ln["customization_text"]})))
        pricing.take_stock(ln["menu_item_id"], ln["quantity"], now)
    log_status(order_id, "pending_payment", user_id)
    return order_id


# --------------------------------------------------------------------------- reading
def can_view(user, order):
    if is_staff(user) or order["user_id"] == user["id"]:
        return True
    if order["group_id"]:
        return bool(query_one("SELECT id FROM group_members WHERE group_id=%s AND user_id=%s",
                              (order["group_id"], user["id"])))
    return False


def _item_rows(order_id):
    out = []
    for it in query_all("SELECT oi.*, u.name AS added_by_name FROM order_items oi "
                        "LEFT JOIN users u ON u.id = oi.added_by WHERE oi.order_id=%s ORDER BY oi.id", (order_id,)):
        custom = pricing.parse_customization(it["customization"])
        out.append({
            "id": it["id"], "menu_item_id": it["menu_item_id"], "name": it["item_name"],
            "quantity": it["quantity"], "unit_price": float(it["unit_price"]),
            "discount_pct": float(it["discount_pct"]), "extras_total": float(it["extras_total"]),
            "line_total": float(it["line_total"]), "customization_text": custom.get("text", ""),
            "customization": custom, "added_by": it["added_by"], "added_by_name": it["added_by_name"],
        })
    return out


def order_summary(order):
    slot = slots.slot_info(order["slot_id"])
    return {"id": order["id"], "order_no": order["order_no"], "status": order["status"],
            "status_label": STATUS_LABELS.get(order["status"], order["status"]),
            "order_type": order["order_type"], "total": float(order["total"]),
            "created_at": order["created_at"], "slot": slot, "group_id": order["group_id"]}


def edit_blocked(order, user):
    """None when this customer may edit the pre-order, otherwise (http_status, reason shown on screen)."""
    if order["user_id"] != user["id"]:
        return 403, "Only the customer who placed the order can edit it."
    if order["group_id"]:
        return 409, "Group orders can only be changed by the restaurant staff."
    reasons = {
        "pending_payment": "This order is still waiting for payment. You can edit it after you have paid.",
        "preparing": "The kitchen has already started preparing this order, so it can no longer be edited.",
        "ready": "This order is already ready, so it can no longer be edited.",
        "completed": "This order is completed and can no longer be edited.",
        "cancelled": "This order was cancelled and can no longer be edited.",
    }
    return None if order["status"] == "placed" else (409, reasons.get(order["status"], "This order cannot be edited."))


def cancel_blocked(order, user):
    """None when this customer may cancel the pre-order, otherwise (http_status, reason shown on screen)."""
    if order["user_id"] != user["id"]:
        return 403, "Only the customer who placed the order can cancel it. Kitchen staff cancel from the kitchen screen."
    if order["group_id"]:
        return 409, ("This is a group order. The host cancels it from the group page before anyone pays, "
                     "otherwise ask the restaurant staff to cancel and refund it.")
    reasons = {
        "preparing": "The kitchen has already started preparing this order, so it can no longer be cancelled.",
        "ready": "This order is already ready, so it can no longer be cancelled.",
        "completed": "This order is completed and can no longer be cancelled.",
        "cancelled": "This order is already cancelled.",
    }
    ok = order["status"] in ("pending_payment", "placed")
    return None if ok else (409, reasons.get(order["status"], "This order cannot be cancelled."))


def _modifications(order_id):
    rows = query_all("SELECT m.*, u.name AS changed_by_name FROM order_modifications m "
                     "JOIN users u ON u.id = m.changed_by WHERE m.order_id=%s ORDER BY m.id", (order_id,))
    return [{"id": r["id"], "field": r["field_name"], "label": FIELD_LABELS.get(r["field_name"], r["field_name"]),
             "old_value": r["old_value"], "new_value": r["new_value"],
             "changed_by_name": r["changed_by_name"], "changed_at": r["changed_at"]} for r in rows]


def order_detail(order, viewer=None):
    """Everything the order page needs. Pass the logged-in user as `viewer` to also get the
    edit / cancel buttons' state (actions) with the reason when a button is not available."""
    payments = query_all(
        "SELECT p.*, u.name AS payer_name FROM payments p JOIN users u ON u.id=p.payer_id "
        "WHERE p.order_id=%s AND p.status <> 'voided' ORDER BY p.id", (order["id"],))
    log = query_all("SELECT status, note, changed_at FROM order_status_log WHERE order_id=%s ORDER BY id",
                    (order["id"],))
    owner = query_one("SELECT id, name FROM users WHERE id=%s", (order["user_id"],))
    group = None
    if order["group_id"]:
        g = query_one("SELECT id, code, name, split_mode FROM group_orders WHERE id=%s", (order["group_id"],))
        group = g
    paid = sum((pricing.D(p["amount"]) for p in payments if p["status"] == "success"), pricing.D(0))
    refund_list = refunds.list_for_order(order["id"])
    refunded = sum((pricing.D(r["amount"]) for r in refund_list if r["status"] == "success"), pricing.D(0))
    cancel_row = query_one("SELECT cancelled_by, reason, cancelled_at FROM order_cancellations WHERE order_id=%s",
                           (order["id"],))
    detail = order_summary(order)
    detail.update({
        "subtotal": float(order["subtotal"]), "discount_total": float(order["discount_total"]),
        "special_instructions": order["special_instructions"], "customer": owner, "group": group,
        "items": _item_rows(order["id"]),
        "payments": [{"id": p["id"], "method": p["method"], "amount": float(p["amount"]), "status": p["status"],
                      "txn_ref": p["txn_ref"], "failure_reason": p["failure_reason"],
                      "payer_name": p["payer_name"], "created_at": p["created_at"]} for p in payments],
        "paid_total": float(paid),
        "refunds": refund_list, "refunded_total": float(refunded),
        "cancellation": None if not cancel_row else {
            "cancelled_by": cancel_row["cancelled_by"], "cancelled_by_label": CANCEL_WHO.get(cancel_row["cancelled_by"]),
            "reason": cancel_row["reason"], "at": cancel_row["cancelled_at"]},
        "modifications": _modifications(order["id"]),
        "status_log": [{"status": r["status"], "label": STATUS_LABELS.get(r["status"], r["status"]),
                        "note": r["note"], "at": r["changed_at"]} for r in log],
        "restaurant_name": get_settings()["restaurant_name"],
        "hold_minutes": get_settings()["payment_hold_minutes"],
    })
    if viewer:
        edit, cancel = edit_blocked(order, viewer), cancel_blocked(order, viewer)
        detail["actions"] = {"can_edit": edit is None, "edit_reason": edit[1] if edit else None,
                             "can_cancel": cancel is None, "cancel_reason": cancel[1] if cancel else None}
    return detail


def _slot_text(slot_id):
    s = slots.slot_info(slot_id)
    return f"{s['date']} {s['start']}-{s['end']}" if s else ""


def edit_order(order, user, data):
    """Edit a paid pre-order that the kitchen has not started: time slot, order type, special instructions.
    The caller has locked the order row. Returns the list of field names that really changed.
    Rules: owner only, not a group order, status must be 'placed'. Every change is written to
    order_modifications (old value, new value, who, when) so the customer and the kitchen can see the history."""
    blocked = edit_blocked(order, user)
    if blocked:
        raise ApiError(blocked[1], blocked[0])
    if not any(k in data for k in ("slot_id", "order_type", "special_instructions")):
        raise ApiError("Please change the time slot, the order type or the special instructions.")

    new_slot_id, new_type, new_note = order["slot_id"], order["order_type"], order["special_instructions"]
    if "order_type" in data:
        new_type = data["order_type"]
        if new_type not in ORDER_TYPES:
            raise ApiError("Order type must be pickup or dine_in.")
    if "special_instructions" in data:
        new_note = clean_text(data["special_instructions"], 300, field="Special instructions") or None
    slot_changed = "slot_id" in data and to_int(data["slot_id"], "Time slot", 1) != order["slot_id"]
    if "slot_id" in data:
        wanted = to_int(data["slot_id"], "Time slot", 1)
        if slot_changed:
            new_slot_id = slots.reserve_slot(wanted)["id"]     # slot must exist and still be far enough ahead (lead time)

    changes = []                                                # (field, old text, new text)
    if new_slot_id != order["slot_id"]:
        changes.append(("time_slot", _slot_text(order["slot_id"]), _slot_text(new_slot_id)))
    if new_type != order["order_type"]:
        changes.append(("order_type", order["order_type"], new_type))
    if (new_note or "") != (order["special_instructions"] or ""):
        changes.append(("special_instructions", order["special_instructions"] or "", new_note or ""))
    if not changes:
        raise ApiError("You have not changed anything.")

    # Becoming dine-in, or moving a dine-in order to another slot, needs a free table there.
    if new_type == "dine_in" and (new_type != order["order_type"] or new_slot_id != order["slot_id"]):
        slots.check_dine_in_capacity(new_slot_id, ignore_order_id=order["id"])

    now = timeutil.now()
    execute("UPDATE orders SET slot_id=%s, order_type=%s, special_instructions=%s, updated_at=%s WHERE id=%s",
            (new_slot_id, new_type, new_note, now, order["id"]))      # the old slot is released automatically
    for field, old, new in changes:
        execute("INSERT INTO order_modifications (order_id, field_name, old_value, new_value, changed_by, changed_at)"
                " VALUES (%s,%s,%s,%s,%s,%s)", (order["id"], field, old, new, user["id"], now))
    return [c[0] for c in changes]


def orders_for_user(user_id):
    rows = query_all(
        "SELECT * FROM orders WHERE user_id=%s OR id IN (SELECT go.order_id FROM group_shares gs "
        "JOIN group_orders go ON go.id = gs.group_id WHERE gs.user_id=%s AND go.order_id IS NOT NULL) "
        "ORDER BY id DESC LIMIT 50", (user_id, user_id))
    counts = {}
    if rows:
        ids = [r["id"] for r in rows]
        for c in query_all(f"SELECT order_id, SUM(quantity) AS q FROM order_items WHERE order_id IN "
                           f"({in_clause(len(ids))}) GROUP BY order_id", ids):
            counts[c["order_id"]] = int(c["q"])
    out = []
    for r in rows:
        s = order_summary(r)
        s["item_count"] = counts.get(r["id"], 0)
        out.append(s)
    return out


# --------------------------------------------------------------------------- kitchen screen
def kitchen_orders():
    cfg = get_settings()
    now = timeutil.now()
    rows = query_all(f"SELECT * FROM orders WHERE status IN ({in_clause(len(ACTIVE_KITCHEN))}) ORDER BY created_at",
                     ACTIVE_KITCHEN)
    edited = {}                                               # order id -> fields the customer changed
    if rows:
        for m in query_all(f"SELECT DISTINCT order_id, field_name FROM order_modifications WHERE order_id IN "
                           f"({in_clause(len(rows))})", [r["id"] for r in rows]):
            edited.setdefault(m["order_id"], []).append(FIELD_LABELS.get(m["field_name"], m["field_name"]))
    out = []
    for r in rows:
        slot = query_one("SELECT slot_date, start_time FROM time_slots WHERE id=%s", (r["slot_id"],)) \
            if r["slot_id"] else None
        if slot:
            due = timeutil.combine(slot["slot_date"], slot["start_time"])
        else:
            due = r["created_at"] + timedelta(minutes=cfg["avg_prep_minutes"])
        minutes_to_due = int((due - now).total_seconds() // 60)
        if r["status"] == "ready":
            urgency = "green"
        elif minutes_to_due < 0:
            urgency = "red"
        elif minutes_to_due <= cfg["avg_prep_minutes"]:
            urgency = "amber"
        else:
            urgency = "green"
        customer = query_one("SELECT name FROM users WHERE id=%s", (r["user_id"],))
        entry = order_summary(r)
        entry.update({"items": _item_rows(r["id"]), "special_instructions": r["special_instructions"],
                      "customer_name": customer["name"] if customer else "", "urgency": urgency,
                      "minutes_to_due": minutes_to_due, "allowed_next": list(TRANSITIONS.get(r["status"], ())),
                      "edited": r["id"] in edited, "edited_fields": edited.get(r["id"], [])})
        out.append(entry)
    order = {"red": 0, "amber": 1, "green": 2}
    out.sort(key=lambda e: (order[e["urgency"]], e["minutes_to_due"]))
    return out
