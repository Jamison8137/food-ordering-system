"""Flask application factory. `python app.py` serves both the API (/api/...) and the Vue frontend."""
import os
from datetime import date, datetime, timedelta
from decimal import Decimal

from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

import db
from config import Config
from security import ApiError


class AppJSONProvider(DefaultJSONProvider):
    """MySQL returns Decimal / date / datetime / timedelta, which plain JSON cannot encode."""
    sort_keys = False

    @staticmethod
    def default(o):
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, datetime):
            return o.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(o, date):
            return o.isoformat()
        if isinstance(o, timedelta):
            total = int(o.total_seconds())
            return f"{total // 3600:02d}:{total % 3600 // 60:02d}"
        return DefaultJSONProvider.default(o)


def create_app():
    app = Flask(__name__, static_folder=None)
    app.json = AppJSONProvider(app)
    app.config["MAX_CONTENT_LENGTH"] = Config.MAX_CONTENT_LENGTH

    from routes import admin, auth, groups, inventory, menu, orders, payments, saved_reports, staff
    for module in (auth, menu, orders, groups, staff, admin, saved_reports, payments, inventory):
        app.register_blueprint(module.bp, url_prefix="/api")

    # ------------------------------------------------------------------ transaction + headers
    @app.after_request
    def finish(response):
        db.finish_request(commit=response.status_code < 400)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Access-Control-Allow-Origin"] = Config.CORS_ORIGIN
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        return response

    @app.teardown_request
    def cleanup(exc):
        if exc is not None:
            db.finish_request(commit=False)

    @app.route("/api/<path:_>", methods=["OPTIONS"])
    def preflight(_):
        return ("", 204)

    # ------------------------------------------------------------------ errors (always JSON)
    @app.errorhandler(ApiError)
    def api_error(e):
        return jsonify({"error": e.message, **e.extra}), e.status

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith("/api/") or e.code != 404:
            return jsonify({"error": e.description or e.name}), e.code
        return send_from_directory(Config.FRONTEND_DIR, "index.html")      # SPA fallback

    @app.errorhandler(Exception)
    def unexpected(e):
        app.logger.exception("Unhandled error")
        return jsonify({"error": "Something went wrong on the server. Please try again."}), 500

    # ------------------------------------------------------------------ static files
    @app.get("/uploads/<path:filename>")
    def uploads(filename):
        return send_from_directory(Config.UPLOAD_DIR, filename)

    @app.get("/")
    def index():
        return send_from_directory(Config.FRONTEND_DIR, "index.html")

    @app.get("/<path:filename>")
    def frontend(filename):
        if filename.startswith("api/"):
            return jsonify({"error": "Not found"}), 404
        full = os.path.join(Config.FRONTEND_DIR, filename)
        if os.path.isfile(full):
            return send_from_directory(Config.FRONTEND_DIR, filename)
        return send_from_directory(Config.FRONTEND_DIR, "index.html")

    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"Food Ordering System running on http://127.0.0.1:{port}")
    create_app().run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
