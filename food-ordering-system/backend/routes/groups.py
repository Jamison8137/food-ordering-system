"""Group Pre-Ordering & Bill Splitting (Unique Function 2).

Flow: host creates a group -> friends join through the share link / QR code and add their own items ->
host locks the cart (creates ONE order and splits the bill) -> every participant pays their own share ->
once the gateway has authorised every share the order is released to the kitchen."""
import json
import secrets

from flask import Blueprint, g, jsonify

import timeutil
from db import execute, execute_count, query_all, query_one
from security import ApiError, clean_text, deny_kitchen_staff, json_body, login_required, to_int
from services import orders as order_service
from services import payments, pricing, slots

bp = Blueprint("groups", __name__)

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # no 0/O/1/I to avoid typing mistakes
ORDER_TYPES = ("pickup", "dine_in")
SPLIT_MODES = ("equal", "itemized")


# --------------------------------------------------------------------------- helpers
def _new_code():
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not query_one("SELECT id FROM group_orders WHERE code=%s", (code,)):
            return code


def _group(code, for_update=False):
    row = query_one("SELECT * FROM group_orders WHERE code=%s" + (" FOR UPDATE" if for_update else ""),
                    (str(code).upper(),))
    if not row:
        raise ApiError("Group order not found.", 404)
    return row


def _is_member(group, user_id):
    return bool(query_one("SELECT id FROM group_members WHERE group_id=%s AND user_id=%s", (group["id"], user_id)))


def _require_member(group):
    if not _is_member(group, g.user["id"]):
        raise ApiError("Join this group order first.", 403)


def _require_host(group):
    if group["host_id"] != g.user["id"]:
        raise ApiError("Only the host can do this.", 403)


def _require_open(group):
    if group["status"] != "open":
        raise ApiError("This group order is already locked.", 409)


def compute_shares(lines, split_mode, host_id):
    """Bill splitting in whole cents so the shares always add up to the order total.
    Only members who added at least one item take part.
    equal    -> total / people; leftover cents go to the host
    itemized -> each person pays for their own items (discounts already inside the line totals)"""
    by_user = {}
    for ln in lines:
        by_user[ln["added_by"]] = by_user.get(ln["added_by"], 0) + pricing.cents(ln["line_total"])
    if not by_user:
        return {}
    if split_mode == "itemized":
        return dict(by_user)
    users = list(by_user)
    base, remainder = divmod(sum(by_user.values()), len(users))
    shares = {u: base for u in users}
    shares[host_id if host_id in shares else users[0]] += remainder
    return shares


def group_view(group, viewer_id):
    host = query_one("SELECT id, name FROM users WHERE id=%s", (group["host_id"],))
    members = query_all("SELECT gm.user_id, u.name FROM group_members gm JOIN users u ON u.id = gm.user_id "
                        "WHERE gm.group_id=%s ORDER BY gm.id", (group["id"],))
    if group["order_id"]:                                  # locked: show the frozen order lines
        order = query_one("SELECT * FROM orders WHERE id=%s", (group["order_id"],))
        lines = [dict(ln, line_total=ln["line_total"]) for ln in order_service.order_detail(order)["items"]]
        totals = {"subtotal": float(order["subtotal"]), "discount_total": float(order["discount_total"]),
                  "total": float(order["total"]), "errors": []}
        order_info = order_service.order_summary(order)
    else:                                                  # open: price the live cart
        rows = query_all("SELECT * FROM group_items WHERE group_id=%s ORDER BY id", (group["id"],))
        raw = [{"menu_item_id": r["menu_item_id"], "quantity": r["quantity"],
                "customization": pricing.parse_customization(r["customization"]),
                "ref": r["id"], "added_by": r["user_id"]} for r in rows]
        totals = pricing.price_cart(raw, internal=True)
        lines = totals["lines"]
        for ln in lines:
            ln["id"] = ln["ref"]
        order_info = None

    stored = {s["user_id"]: s for s in query_all("SELECT * FROM group_shares WHERE group_id=%s", (group["id"],))}
    preview = compute_shares(lines, group["split_mode"], group["host_id"]) if not stored else {}
    out_members = []
    for m in members:
        mine = [ln for ln in lines if ln.get("added_by") == m["user_id"]]
        share = None
        if m["user_id"] in stored:
            s = stored[m["user_id"]]
            share = {"amount": float(s["amount"]), "status": s["status"]}
        elif m["user_id"] in preview:
            share = {"amount": preview[m["user_id"]] / 100, "status": "estimate"}
        out_members.append({
            "user_id": m["user_id"], "name": m["name"], "is_host": m["user_id"] == group["host_id"],
            "lines": mine, "items_total": round(sum(ln["line_total"] for ln in mine), 2), "share": share,
        })
    return {
        "id": group["id"], "code": group["code"], "name": group["name"], "status": group["status"],
        "order_type": group["order_type"], "split_mode": group["split_mode"], "host": host,
        "slot": slots.slot_info(group["slot_id"]), "order": order_info,
        "members": out_members, "totals": totals, "me": viewer_id,
        "i_am_host": group["host_id"] == viewer_id,
    }


def _set_slot(group_id, slot_id):
    if slot_id in (None, ""):
        execute("UPDATE group_orders SET slot_id=NULL WHERE id=%s", (group_id,))
        return
    slot = query_one("SELECT id FROM time_slots WHERE id=%s", (to_int(slot_id, "Time slot", 1),))
    if not slot:
        raise ApiError("That time slot does not exist.", 404)
    execute("UPDATE group_orders SET slot_id=%s WHERE id=%s", (slot["id"], group_id))


# --------------------------------------------------------------------------- group lifecycle
@bp.post("/groups")
@login_required()
def create_group():
    deny_kitchen_staff(g.user)
    data = json_body()
    name = clean_text(data.get("name") or f"{g.user['name']}'s group order", 80, True, "Group name")
    order_type = data.get("order_type", "pickup")
    split_mode = data.get("split_mode", "equal")
    if order_type not in ORDER_TYPES or split_mode not in SPLIT_MODES:
        raise ApiError("Invalid order type or split mode.")
    code = _new_code()
    gid = execute("INSERT INTO group_orders (code, name, host_id, order_type, split_mode, status, created_at) "
                  "VALUES (%s,%s,%s,%s,%s,'open',%s)", (code, name, g.user["id"], order_type, split_mode, timeutil.now()))
    execute("INSERT INTO group_members (group_id, user_id, joined_at) VALUES (%s,%s,%s)",
            (gid, g.user["id"], timeutil.now()))
    if data.get("slot_id") not in (None, ""):
        _set_slot(gid, data["slot_id"])
    return jsonify({"group": group_view(_group(code), g.user["id"])}), 201


@bp.get("/groups/mine")
@login_required()
def my_groups():
    deny_kitchen_staff(g.user)
    rows = query_all(
        "SELECT go.code, go.name, go.status, go.created_at, u.name AS host_name, "
        "(SELECT COUNT(*) FROM group_members WHERE group_id = go.id) AS member_count "
        "FROM group_orders go JOIN group_members gm ON gm.group_id = go.id JOIN users u ON u.id = go.host_id "
        "WHERE gm.user_id=%s ORDER BY go.id DESC LIMIT 20", (g.user["id"],))
    return jsonify({"groups": rows})


@bp.post("/groups/<code>/join")
@login_required()
def join_group(code):
    deny_kitchen_staff(g.user)
    group = _group(code)
    if not _is_member(group, g.user["id"]):
        _require_open(group)
        execute("INSERT INTO group_members (group_id, user_id, joined_at) VALUES (%s,%s,%s)",
                (group["id"], g.user["id"], timeutil.now()))
    return jsonify({"group": group_view(group, g.user["id"])})


@bp.get("/groups/<code>")
@login_required()
def get_group(code):
    deny_kitchen_staff(g.user)
    group = _group(code)
    _require_member(group)
    return jsonify({"group": group_view(group, g.user["id"])})


@bp.put("/groups/<code>")
@login_required()
def update_group(code):
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_host(group)
    _require_open(group)
    data = json_body()
    if "name" in data:
        execute("UPDATE group_orders SET name=%s WHERE id=%s", (clean_text(data["name"], 80, True, "Group name"), group["id"]))
    if "order_type" in data:
        if data["order_type"] not in ORDER_TYPES:
            raise ApiError("Invalid order type.")
        execute("UPDATE group_orders SET order_type=%s WHERE id=%s", (data["order_type"], group["id"]))
    if "split_mode" in data:
        if data["split_mode"] not in SPLIT_MODES:
            raise ApiError("Split mode must be equal or itemized.")
        execute("UPDATE group_orders SET split_mode=%s WHERE id=%s", (data["split_mode"], group["id"]))
    if "slot_id" in data:
        _set_slot(group["id"], data["slot_id"])
    return jsonify({"group": group_view(_group(code), g.user["id"])})


# --------------------------------------------------------------------------- shared cart
@bp.post("/groups/<code>/items")
@login_required()
def add_item(code):
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_member(group)
    _require_open(group)
    line = pricing.normalize_raw_line(json_body())
    item = query_one("SELECT * FROM menu_items WHERE id=%s AND is_deleted=0", (line["menu_item_id"],))
    if not item:
        raise ApiError("Item not found.", 404)
    if not pricing.availability(item)[0]:
        raise ApiError(f"{item['name']} is sold out.", 409)
    custom = json.dumps(line["customization"], sort_keys=True)
    same = query_one("SELECT id, quantity FROM group_items WHERE group_id=%s AND user_id=%s AND menu_item_id=%s "
                     "AND customization=%s", (group["id"], g.user["id"], item["id"], custom))
    if same:
        execute("UPDATE group_items SET quantity=%s WHERE id=%s",
                (min(same["quantity"] + line["quantity"], pricing.MAX_QTY), same["id"]))
    else:
        execute("INSERT INTO group_items (group_id, user_id, menu_item_id, quantity, customization) "
                "VALUES (%s,%s,%s,%s,%s)", (group["id"], g.user["id"], item["id"], line["quantity"], custom))
    return jsonify({"group": group_view(group, g.user["id"])}), 201


def _own_or_host_item(group, item_id):
    row = query_one("SELECT * FROM group_items WHERE id=%s AND group_id=%s", (item_id, group["id"]))
    if not row:
        raise ApiError("Item not found in this group order.", 404)
    if row["user_id"] != g.user["id"] and group["host_id"] != g.user["id"]:
        raise ApiError("You can only change your own items.", 403)
    return row


@bp.put("/groups/<code>/items/<int:item_id>")
@login_required()
def change_item(code, item_id):
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_member(group)
    _require_open(group)
    _own_or_host_item(group, item_id)
    qty = to_int(json_body().get("quantity"), "Quantity", 1, pricing.MAX_QTY)
    execute("UPDATE group_items SET quantity=%s WHERE id=%s", (qty, item_id))
    return jsonify({"group": group_view(group, g.user["id"])})


@bp.delete("/groups/<code>/items/<int:item_id>")
@login_required()
def remove_item(code, item_id):
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_member(group)
    _require_open(group)
    _own_or_host_item(group, item_id)
    execute("DELETE FROM group_items WHERE id=%s", (item_id,))
    return jsonify({"group": group_view(group, g.user["id"])})


# --------------------------------------------------------------------------- lock, pay, cancel
@bp.post("/groups/<code>/lock")
@login_required()
def lock_group(code):
    """Host closes the shared cart: creates one order (stock + time slot reserved) and the per-person shares."""
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_host(group)
    _require_open(group)
    rows = query_all("SELECT * FROM group_items WHERE group_id=%s ORDER BY id", (group["id"],))
    if not rows:
        raise ApiError("Add at least one item before locking the group order.")
    raw = [{"menu_item_id": r["menu_item_id"], "quantity": r["quantity"],
            "customization": pricing.parse_customization(r["customization"]),
            "ref": r["id"], "added_by": r["user_id"]} for r in rows]
    order_id = order_service.create_order(group["host_id"], raw, group["slot_id"], group["order_type"],
                                          None, group_id=group["id"], internal=True)
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    items = order_service.order_detail(order)["items"]
    shares = compute_shares(items, group["split_mode"], group["host_id"])
    for uid, c in shares.items():
        execute("INSERT INTO group_shares (group_id, user_id, amount, status) VALUES (%s,%s,%s,'unpaid')",
                (group["id"], uid, c / 100))
    execute("UPDATE group_orders SET status='locked', order_id=%s, slot_id=%s WHERE id=%s",
            (order_id, order["slot_id"], group["id"]))
    for uid, c in shares.items():
        order_service.notify(uid, order_id, f"Group order '{group['name']}' is locked. Your share is RM {c / 100:.2f}.")
    return jsonify({"group": group_view(_group(code), g.user["id"])})


@bp.post("/groups/<code>/pay")
@login_required()
def pay_share(code):
    deny_kitchen_staff(g.user)
    data = json_body()
    group = _group(code, for_update=True)
    _require_member(group)
    if group["status"] != "locked":
        raise ApiError("This group order is not waiting for payment.", 409)
    order = query_one("SELECT * FROM orders WHERE id=%s FOR UPDATE", (group["order_id"],))
    if order["status"] != "pending_payment":
        raise ApiError("This group order can no longer be paid.", 409)
    share = query_one("SELECT * FROM group_shares WHERE group_id=%s AND user_id=%s", (group["id"], g.user["id"]))
    if not share:
        raise ApiError("You have no items in this group order, so you have nothing to pay.", 409)
    if share["status"] == "paid":
        raise ApiError("You have already paid your share.", 409)
    ok, payment = payments.pay(order, g.user["id"], data.get("method"), share["amount"], data.get("simulate", "success"))
    sent = False
    if ok:
        execute("UPDATE group_shares SET status='paid', payment_id=%s WHERE id=%s", (payment["id"], share["id"]))
        sent = payments.release_if_fully_paid(order["id"])
    msg = ("Payment successful." + (" Everyone has paid - the order was sent to the kitchen." if sent else
                                    " Waiting for the other members to pay.")) if ok else \
        f"{payment['failure_reason']}. Nothing was charged to the order - please try again."
    return jsonify({"ok": ok, "payment": payment, "message": msg, "group": group_view(_group(code), g.user["id"])})


@bp.post("/groups/<code>/cancel")
@login_required()
def cancel_group(code):
    deny_kitchen_staff(g.user)
    group = _group(code, for_update=True)
    _require_host(group)
    if group["status"] == "open":
        execute("UPDATE group_orders SET status='cancelled' WHERE id=%s", (group["id"],))
    elif group["status"] == "locked":
        paid = query_one("SELECT COUNT(*) AS n FROM group_shares WHERE group_id=%s AND status='paid'", (group["id"],))["n"]
        if paid:
            raise ApiError("Some members have already paid. Ask the restaurant staff to cancel and refund.", 409)
        order_service.cancel_order(group["order_id"], "customer", "Cancelled by the host before anyone paid.",
                                   g.user["id"], message=f"Group order '{group['name']}' was cancelled by the host.")
    else:
        raise ApiError("This group order is already closed.", 409)
    return jsonify({"group": group_view(_group(code), g.user["id"])})
