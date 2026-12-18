"""User Authentication & Account Management."""
from flask import Blueprint, g, jsonify

import timeutil
from db import execute, query_one
from services import accounts
from security import (ApiError, check_password_rules, clean_email, clean_phone, clean_text, create_token,
                      hash_password, json_body, login_required, verify_password)

bp = Blueprint("auth", __name__)


def public_user(u):
    return {"id": u["id"], "name": u["name"], "email": u["email"], "phone": u.get("phone"), "role": u["role"]}


@bp.post("/auth/register")
def register():
    data = json_body()
    name = clean_text(data.get("name"), 100, True, "Name")
    if len(name) < 2:
        raise ApiError("Name must be at least 2 characters.")
    email = clean_email(data.get("email"))
    phone = clean_phone(data.get("phone"))
    password = data.get("password")
    check_password_rules(password)
    if query_one("SELECT id FROM users WHERE email=%s", (email,)):
        raise ApiError("An account with this email already exists.", 409)
    uid = execute("INSERT INTO users (name, email, phone, password_hash, role, created_at) "
                  "VALUES (%s,%s,%s,%s,'customer',%s)",
                  (name, email, phone, hash_password(password), timeutil.now()))
    user = query_one("SELECT id, name, email, phone, role FROM users WHERE id=%s", (uid,))
    return jsonify({"token": create_token(user), "user": public_user(user)}), 201


@bp.post("/auth/login")
def login():
    data = json_body()
    email = clean_text(data.get("email"), 150).lower()
    password = data.get("password") or ""
    user = query_one("SELECT * FROM users WHERE email=%s", (email,))
    if user and accounts.is_deleted_email(user["email"]):
        user = None                                     # deleted accounts can never log in
    # same message for unknown email and wrong password (does not reveal which accounts exist)
    if not user or not isinstance(password, str) or not verify_password(password, user["password_hash"]):
        raise ApiError("Invalid email or password.", 401)
    return jsonify({"token": create_token(user), "user": public_user(user)})


@bp.get("/auth/me")
@login_required()
def me():
    return jsonify({"user": public_user(g.user)})


@bp.put("/auth/me")
@login_required()
def update_profile():
    data = json_body()
    name = clean_text(data.get("name", g.user["name"]), 100, True, "Name")
    phone = clean_phone(data.get("phone", g.user["phone"]))
    execute("UPDATE users SET name=%s, phone=%s WHERE id=%s", (name, phone, g.user["id"]))
    user = query_one("SELECT id, name, email, phone, role FROM users WHERE id=%s", (g.user["id"],))
    return jsonify({"user": public_user(user)})


@bp.put("/auth/password")
@login_required()
def change_password():
    data = json_body()
    row = query_one("SELECT password_hash FROM users WHERE id=%s", (g.user["id"],))
    if not verify_password(data.get("current_password") or "", row["password_hash"]):
        raise ApiError("Current password is incorrect.", 403)
    check_password_rules(data.get("new_password"))
    if verify_password(data["new_password"], row["password_hash"]):
        raise ApiError("New password must be different from your current password.")
    execute("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(data["new_password"]), g.user["id"]))
    return jsonify({"ok": True})


@bp.delete("/auth/me")
@login_required()
def delete_my_account():
    """Customers delete their own account (password required). Staff and managers are removed by a manager
    or the superadmin from Settings, so the restaurant never ends up without anyone who can run it."""
    if g.user["role"] != "customer":
        raise ApiError("Staff accounts are deleted by a manager or the superadmin (Settings > Staff accounts).", 403)
    row = query_one("SELECT password_hash FROM users WHERE id=%s", (g.user["id"],))
    if not verify_password(json_body().get("password") or "", row["password_hash"]):
        raise ApiError("Password is incorrect.", 403)
    blockers = accounts.customer_blockers(g.user["id"])
    if blockers:
        raise ApiError(blockers[0], 409)
    result = accounts.remove_user(g.user["id"])
    return jsonify({"ok": True, "result": result})
