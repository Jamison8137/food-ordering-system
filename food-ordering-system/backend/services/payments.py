"""Payment processing. The built-in sandbox gateway stands in for a real provider
(Stripe, Billplz, iPay88 ...). No card numbers are ever collected or stored here:
a real integration would use the provider's hosted fields / redirect page."""
import uuid

import timeutil
from db import execute, query_one
from security import ApiError
from services import orders as order_service
from services import pricing
from config import Config

METHODS = {"ewallet": "E-Wallet", "card": "Credit / Debit Card", "online_banking": "Online Banking"}
SIMULATIONS = ("success", "decline", "timeout")


def charge_gateway(method, amount, simulate):
    """Returns (ok, reference, failure_reason)."""
    if Config.GATEWAY_MODE != "sandbox":
        raise ApiError("No live payment gateway is configured.", 501)
    ref = "TXN" + uuid.uuid4().hex[:14].upper()
    if simulate == "decline":
        return False, ref, "Payment declined by the bank"
    if simulate == "timeout":
        return False, ref, "Payment gateway timed out"
    return True, ref, None


def pay(order, payer_id, method, amount, simulate="success"):
    """Record one payment attempt. Returns (ok, payment_row_dict). A failed attempt is stored but leaves
    the order untouched, so the customer can retry without creating a duplicate order."""
    if method not in METHODS:
        raise ApiError("Please choose a valid payment method.")
    if simulate not in SIMULATIONS:
        raise ApiError("Invalid sandbox outcome.")
    ok, ref, reason = charge_gateway(method, amount, simulate)
    status = "success" if ok else "failed"
    pid = execute(
        "INSERT INTO payments (order_id, payer_id, method, amount, status, txn_ref, failure_reason, created_at)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        (order["id"], payer_id, method, amount, status, ref, reason, timeutil.now()))
    return ok, {"id": pid, "method": method, "amount": float(amount), "status": status,
                "txn_ref": ref, "failure_reason": reason}


def release_if_fully_paid(order_id):
    """Payment Verification Control: the kitchen only sees the order once the gateway has
    authorised the full amount."""
    order = query_one("SELECT * FROM orders WHERE id=%s", (order_id,))
    paid = query_one("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE order_id=%s AND status='success'",
                     (order_id,))["s"]
    if order["status"] == "pending_payment" and pricing.money(paid) >= pricing.money(order["total"]):
        order_service.set_status(order_id, "placed", order["user_id"])
        return True
    return False
