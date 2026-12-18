"""Central configuration. Every value can be overridden with an environment variable."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _env(name, default):
    return os.environ.get(name, default)


class Config:
    # --- MySQL (XAMPP defaults: user root, empty password) -------------------
    DB_HOST = _env("DB_HOST", "127.0.0.1")
    DB_PORT = int(_env("DB_PORT", "3306"))
    DB_USER = _env("DB_USER", "root")
    DB_PASSWORD = _env("DB_PASSWORD", "")
    DB_NAME = _env("DB_NAME", "food_ordering")

    # --- Security ------------------------------------------------------------
    SECRET_KEY = _env("SECRET_KEY", "change-this-secret-before-deploying")
    TOKEN_HOURS = int(_env("TOKEN_HOURS", "8"))
    CORS_ORIGIN = _env("CORS_ORIGIN", "*")      # restrict to your site in production

    # --- Misc ----------------------------------------------------------------
    APP_TIMEZONE = _env("APP_TIMEZONE", "Asia/Kuala_Lumpur")
    GATEWAY_MODE = _env("GATEWAY_MODE", "sandbox")   # sandbox = built-in mock gateway
    UPLOAD_DIR = _env("UPLOAD_DIR", os.path.join(BASE_DIR, "uploads"))
    FRONTEND_DIR = _env("FRONTEND_DIR", os.path.join(os.path.dirname(BASE_DIR), "frontend"))
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024         # 2 MB uploads
    ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "webp", "gif"}
