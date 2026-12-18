"""Refunds (Module 3 Pre-ordering and Module 4 Digital Payments share this).

Design rules, so the payment history stays trustworthy:
  * The original payment row is NEVER changed. Its refund is a separate row in the `refunds` table.
  * One payment can be refunded only once: `refunds.payment_id` is UNIQUE and we check before inserting.
  * A refund starts as 'processing', the gateway answers, then it becomes 'success' or 'failed'.
    The sandbox gateway always answers 'success' at once (a real gateway may take days).
"""
import uuid

import timeutil
from config import Config
from db import execute, query_all, query_one
from security import ApiError

REFUND_OK = "Refund Successful \u2013 Your refund has been successfully processed."


def gateway_refund(payment, ref):
    """Ask the (sandbox) gateway to send the money back. Returns (ok, failure_reason).
    This is the one place to replace with a real provider call."""
    if Config.GATEWAY_MODE != "sandbox":
        raise ApiError("No live payment gateway is configured.", 501)
    return True, None


def _row(r):
    return {"id": r["id"], "payment_id": r["payment_id"], "order_id": r["order_id"], "amount": float(r["amount"]),
            "status": r["status"], "cancelled_by": r["cancelled_by"], "reason": r["reason"],
            "txn_ref": r["txn_ref"], "created_at": r["created_at"], "completed_at": r["completed_at"]}


def refund_order(order, cancelled_by, reason):
    """Refund every successful payment of a cancelled order, each one only once.
    Returns the refund rows that were created now (an unpaid order returns an empty list)."""
    created = []
    for pay in query_all("SELECT * FROM payments WHERE order_id=%s AND status='success' ORDER BY id", (order["id"],)):
        if query_one("SELECT id FROM refunds WHERE payment_id=%s", (pay["id"],)):
            continue                                              # duplicate refund prevented
        now = timeutil.now()
        ref = "RFD" + uuid.uuid4().hex[:14].upper()
        refund_id = execute(
            "INSERT INTO refunds (payment_id, order_id, amount, status, cancelled_by, reason, txn_ref, created_at)"
            " VALUES (%s,%s,%s,'processing',%s,%s,%s,%s)",
            (pay["id"], order["id"], pay["amount"], cancelled_by, reason, ref, now))
        ok, _why = gateway_refund(pay, ref)
        execute("UPDATE refunds SET status=%s, completed_at=%s WHERE id=%s",
                ("success" if ok else "failed", timeutil.now() if ok else None, refund_id))
        row = _row(query_one("SELECT * FROM refunds WHERE id=%s", (refund_id,)))
        row["payer_id"] = pay["payer_id"]
        created.append(row)
    return created


def list_for_order(order_id):
    """Refunds of one order, with the method of the payment that was refunded."""
    rows = query_all("SELECT r.*, p.method AS method, p.payer_id AS payer_id FROM refunds r "
                     "JOIN payments p ON p.id = r.payment_id WHERE r.order_id=%s ORDER BY r.id", (order_id,))
    return [dict(_row(r), method=r["method"], payer_id=r["payer_id"]) for r in rows]
