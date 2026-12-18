"""Deleting accounts. A person who never ordered or paid anything is removed completely. Anyone who appears in
order, payment or group history is anonymised instead (name 'Deleted user', login disabled), so old orders,
receipts and sales reports stay correct."""
import secrets

import timeutil  # noqa: F401  (kept for symmetry with other services)
from db import execute, query_all, query_one
from security import ApiError, hash_password
from services import orders as order_service

# (table, column) pairs that point at users.id
REFERENCES = [("orders", "user_id"), ("payments", "payer_id"), ("group_orders", "host_id"),
              ("group_members", "user_id"), ("group_items", "user_id"), ("group_shares", "user_id"),
              ("order_items", "added_by"), ("order_status_log", "changed_by"), ("order_modifications", "changed_by"),
              ("sales_reports", "user_id"), ("payment_voids", "voided_by")]


def is_deleted_email(email):
    return str(email).endswith("@deleted.invalid")


def _has_history(uid):
    # table and column names come from the constant list above, never from user input
    return any(query_one(f"SELECT 1 AS x FROM {t} WHERE {c}=%s LIMIT 1", (uid,)) for t, c in REFERENCES)


def customer_blockers(uid):
    """Reasons a customer cannot delete the account right now (an empty list means it is fine)."""
    out = []
    if query_one("SELECT id FROM orders WHERE user_id=%s AND status IN ('placed','preparing','ready') LIMIT 1", (uid,)):
        out.append("You still have an order in progress. Wait until it is completed first.")
    if query_one("SELECT id FROM group_orders WHERE host_id=%s AND status IN ('open','locked') LIMIT 1", (uid,)):
        out.append("You are hosting a group order that is still open. Cancel or finish it first.")
    if query_one("SELECT gs.id FROM group_shares gs JOIN group_orders go ON go.id=gs.group_id "
                 "WHERE gs.user_id=%s AND gs.status='unpaid' AND go.status='locked' LIMIT 1", (uid,)):
        out.append("You still owe your share of a group order. Pay it first.")
    return out


def remove_user(uid):
    """Delete or anonymise one account. Returns 'deleted' or 'anonymised'."""
    # unpaid orders never became real: cancel them so their stock and time slot are released
    for row in query_all("SELECT id FROM orders WHERE user_id=%s AND status='pending_payment' AND group_id IS NULL", (uid,)):
        order_service.cancel_order(row["id"], "customer", "The account was deleted.", uid)
    # leave open groups that somebody else hosts
    execute("DELETE FROM group_items WHERE user_id=%s AND group_id IN "
            "(SELECT id FROM group_orders WHERE status='open' AND host_id<>%s)", (uid, uid))
    execute("DELETE FROM group_members WHERE user_id=%s AND group_id IN "
            "(SELECT id FROM group_orders WHERE status='open' AND host_id<>%s)", (uid, uid))
    execute("DELETE FROM notifications WHERE user_id=%s", (uid,))
    if not _has_history(uid):
        execute("DELETE FROM users WHERE id=%s", (uid,))
        return "deleted"
    execute("UPDATE users SET name='Deleted user', email=%s, phone=NULL, role='customer', password_hash=%s WHERE id=%s",
            (f"deleted-{uid}@deleted.invalid", hash_password(secrets.token_urlsafe(24)), uid))
    return "anonymised"
