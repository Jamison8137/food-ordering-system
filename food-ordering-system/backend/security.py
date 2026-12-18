"""Authentication, role-based access control and input validation helpers."""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps

import jwt
from flask import g, request
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import query_one

try:                                   # bcrypt if installed, otherwise PBKDF2 (both are salted hashes)
    import bcrypt
except ImportError:                    # pragma: no cover
    bcrypt = None


class ApiError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


# --------------------------------------------------------------------------- passwords
def hash_password(password):
    if bcrypt:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    return generate_password_hash(password, method="pbkdf2:sha256")


def verify_password(password, stored):
    if stored.startswith("$2") and bcrypt:
        return bcrypt.checkpw(password.encode("utf-8"), stored.encode("ascii"))
    return check_password_hash(stored, password)


# --------------------------------------------------------------------------- tokens / RBAC
LEVEL = {"customer": 0, "staff": 1, "manager": 2, "superadmin": 3}


def create_token(user):
    payload = {"sub": str(user["id"]), "role": user["role"],
               "exp": datetime.now(timezone.utc) + timedelta(hours=Config.TOKEN_HOURS)}
    return jwt.encode(payload, Config.SECRET_KEY, algorithm="HS256")


def _user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        data = jwt.decode(header[7:], Config.SECRET_KEY, algorithms=["HS256"])
        uid = int(data["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
    # role is always re-read from the database, never trusted from the token
    return query_one("SELECT id, name, email, phone, role FROM users WHERE id=%s", (uid,))


def login_required(*roles):
    """@login_required()            any logged-in user
       @login_required("staff")     staff, manager or superadmin
       @login_required("manager")   manager or superadmin
       @login_required("superadmin") superadmin only"""
    needed = min((LEVEL[r] for r in roles), default=0)

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _user_from_request()
            if not user:
                raise ApiError("Please log in to continue.", 401)
            if LEVEL.get(user["role"], 0) < needed:
                raise ApiError("You do not have permission to do this.", 403)
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def optional_user():
    return _user_from_request()


def is_staff(user):
    return LEVEL.get(user["role"], 0) >= LEVEL["staff"]


def deny_kitchen_staff(user):
    """Kitchen staff only work the kitchen screen: they cannot browse, order or join group orders."""
    if user["role"] == "staff":
        raise ApiError("Kitchen staff accounts cannot place or manage customer orders.", 403)


# --------------------------------------------------------------------------- validation
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[0-9+\-\s]{8,20}$")
TAG_RE = re.compile(r"<[^>]*>")
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_text(value, max_len=255, required=False, field="This field"):
    """Strip HTML tags / control characters (XSS defence in depth; Vue also escapes output)."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(f"{field} must be text.")
    value = CTRL_RE.sub("", TAG_RE.sub("", value)).replace("<", "").replace(">", "").strip()
    if required and not value:
        raise ApiError(f"{field} is required.")
    if len(value) > max_len:
        raise ApiError(f"{field} must be at most {max_len} characters.")
    return value


def clean_email(value):
    value = clean_text(value, 150, True, "Email").lower()
    if not EMAIL_RE.match(value):
        raise ApiError("Please enter a valid email address.")
    return value


def clean_phone(value):
    value = clean_text(value, 20)
    if value and not PHONE_RE.match(value):
        raise ApiError("Phone number may only contain digits, spaces, + and -, (8-20 characters).")
    return value or None


def check_password_rules(password):
    if not isinstance(password, str) or not (8 <= len(password) <= 64):
        raise ApiError("Password must be 8-64 characters long.")
    if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        raise ApiError("Password must contain at least one letter and one number.")


def to_int(value, field="value", minimum=None, maximum=None):
    if isinstance(value, bool):
        raise ApiError(f"{field} must be a whole number.")
    try:
        if isinstance(value, float) and value != int(value):
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be a whole number.")
    if minimum is not None and number < minimum:
        raise ApiError(f"{field} must be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise ApiError(f"{field} must be at most {maximum}.")
    return number


def to_decimal(value, field="value", minimum=0, maximum=100000):
    if isinstance(value, bool) or value is None or value == "":
        raise ApiError(f"{field} is required.")
    try:
        number = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ApiError(f"{field} must be a number.")
    if number < minimum or number > maximum:
        raise ApiError(f"{field} must be between {minimum} and {maximum}.")
    return number


def to_bool(value):
    return 1 if value in (True, 1, "1", "true", "True", "on") else 0


def check_hhmm(value, field="Time"):
    if not isinstance(value, str) or not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value):
        raise ApiError(f"{field} must be in HH:MM format.")
    return value


def check_date(value, field="Date"):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be in YYYY-MM-DD format.")


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")
    return data
