"""Module 4 Digital Payments: payment records (Retrieve / Update status / Delete).

Money records are never destroyed, so the three actions are designed like this:
  * RETRIEVE  search by order number or reference, payment method and status.
  * UPDATE    only the transitions in ALLOWED_UPDATES. The one real case is reconciliation: the gateway timed out
              (record = failed) but the bank later confirms the money arrived, so a manager marks it success. The
              order is then released to the kitchen if it is now fully paid, so order status and sales reports
              stay consistent. A refund is never done here: it is a separate record created when an order is cancelled.
  * DELETE    = VOID. Only a FAILED attempt can be deleted (no money ever moved). It is not erased: its status becomes
              'voided', it disappears from receipts and the normal list, and who/why/when is kept in payment_voids.
              A SUCCESS payment can never be deleted (it is proof the customer paid and the refund record points
              at it). To reverse it, cancel the order and the refund is created.
"""
import timeutil
from db import execute, query_all, query_one
from security import ApiError, clean_text
from services import orders as order_service
from services import payments, pricing
from services.payments import METHODS

STATUS_LABELS = {"success": "Success", "failed": "Failed", "voided": "Voided", "refunded": "Refunded (old record)"}
ALLOWED_UPDATES = {"failed": ("success",)}            # current status -> statuses a manager may set


def _row(r):
    refund = {"status": r["refund_status"], "amount": float(r["refund_amount"]), "txn_ref": r["refund_ref"]} \
        if r["refund_status"] else None
    return {"id": r["id"], "order_id": r["order_id"], "order_no": r["order_no"], "order_status": r["order_status"],
            "payer_name": r["payer_name"], "method": r["method"], "method_label": METHODS.get(r["method"], r["method"]),
            "amount": float(r["amount"]), "status": r["status"], "txn_ref": r["txn_ref"],
            "failure_reason": r["failure_reason"], "created_at": r["created_at"], "refund": refund,
            "void": None if not r["voided_at"] else {"reason": r["void_reason"], "at": r["voided_at"],
                                                      "by": r["voided_by_name"]},
            "allowed_updates": list(ALLOWED_UPDATES.get(r["status"], ())),
            "can_void": r["status"] == "failed"}


BASE_SQL = ("SELECT p.*, o.order_no, o.status AS order_status, u.name AS payer_name, "
            "r.status AS refund_status, r.amount AS refund_amount, r.txn_ref AS refund_ref, "
            "v.reason AS void_reason, v.voided_at AS voided_at, vu.name AS voided_by_name "
            "FROM payments p JOIN orders o ON o.id = p.order_id JOIN users u ON u.id = p.payer_id "
            "LEFT JOIN refunds r ON r.payment_id = p.id LEFT JOIN payment_voids v ON v.payment_id = p.id "
            "LEFT JOIN users vu ON vu.id = v.voided_by")


def search(q, method, status, limit=100):
    """Payment records, newest first. Voided records are hidden unless status=voided is asked for."""
    where, args = [], []
    q = clean_text(q, 50, field="Search text")
    if q:
        where.append("(o.order_no LIKE %s OR p.txn_ref LIKE %s)")
        args += [f"%{q}%", f"%{q}%"]
    if method:
        if method not in METHODS:
            raise ApiError("Payment method must be ewallet, card or online_banking.")
        where.append("p.method = %s")
        args.append(method)
    if status:
        if status not in STATUS_LABELS:
            raise ApiError("Status must be success, failed or voided.")
        where.append("p.status = %s")
        args.append(status)
    else:
        where.append("p.status <> 'voided'")
    sql = BASE_SQL + " WHERE " + " AND ".join(where) + " ORDER BY p.id DESC LIMIT %s"
    return [_row(r) for r in query_all(sql, args + [limit])]


def get(payment_id):
    r = query_one(BASE_SQL + " WHERE p.id=%s", (payment_id,))
    if not r:
        raise ApiError("Payment record not found.", 404)
    return _row(r)


def update_status(payment_id, new_status, staff_user):
    pay = query_one("SELECT * FROM payments WHERE id=%s FOR UPDATE", (payment_id,))
    if not pay:
        raise ApiError("Payment record not found.", 404)
    if new_status not in STATUS_LABELS or new_status == "refunded":
        raise ApiError("Status must be success or failed.")
    if new_status == pay["status"]:
        raise ApiError(f"This payment is already '{STATUS_LABELS[pay['status']]}'.", 409)
    if new_status not in ALLOWED_UPDATES.get(pay["status"], ()):
        allowed = ", ".join(STATUS_LABELS[s] for s in ALLOWED_UPDATES.get(pay["status"], ())) or "none"
        raise ApiError(f"A '{STATUS_LABELS[pay['status']]}' payment cannot be changed to "
                       f"'{STATUS_LABELS[new_status]}'. Allowed changes: {allowed}.", 409)

    # failed -> success: the order must still be waiting for this money and must not be overpaid.
    order = query_one("SELECT * FROM orders WHERE id=%s FOR UPDATE", (pay["order_id"],))
    if order["status"] != "pending_payment":
        raise ApiError(f"Order {order['order_no']} is '{order_service.STATUS_LABELS[order['status']]}', so this payment "
                       "can no longer be confirmed. Nothing was changed.", 409)
    paid = query_one("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE order_id=%s AND status='success'",
                     (order["id"],))["s"]
    if pricing.money(paid) + pricing.money(pay["amount"]) > pricing.money(order["total"]):
        raise ApiError("Confirming this payment would pay more than the order total. Nothing was changed.", 409)

    execute("UPDATE payments SET status='success', failure_reason=NULL WHERE id=%s", (payment_id,))
    if order["group_id"]:                                          # a group member's share becomes paid too
        execute("UPDATE group_shares SET status='paid', payment_id=%s WHERE group_id=%s AND user_id=%s "
                "AND status='unpaid'", (payment_id, order["group_id"], pay["payer_id"]))
    order_service.log_status(order["id"], order["status"], staff_user["id"],
                             f"Payment {pay['txn_ref']} confirmed as success by staff")
    released = payments.release_if_fully_paid(order["id"])
    return {"payment": get(payment_id), "order_released": released}


def void(payment_id, reason, staff_user):
    pay = query_one("SELECT * FROM payments WHERE id=%s FOR UPDATE", (payment_id,))
    if not pay:
        raise ApiError("Payment record not found.", 404)
    reason = clean_text(reason, 200, True, "Reason")
    if len(reason) < 3:
        raise ApiError("Please give a reason of at least 3 characters.")
    if pay["status"] == "voided":
        raise ApiError("This payment record is already deleted (voided).", 409)
    if pay["status"] != "failed":
        raise ApiError("Only a failed payment attempt can be deleted. A successful payment is a financial record: "
                       "cancel the order instead and the money is refunded.", 409)
    execute("UPDATE payments SET status='voided' WHERE id=%s", (payment_id,))
    execute("INSERT INTO payment_voids (payment_id, voided_by, reason, voided_at) VALUES (%s,%s,%s,%s)",
            (payment_id, staff_user["id"], reason, timeutil.now()))
