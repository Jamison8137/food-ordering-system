"""Optional: run the whole app WITHOUT MySQL (SQLite file in the temp folder) to try the screens quickly.
    python -m tests.run_demo_sqlite
Production / your assignment demo should use MySQL: python init_db.py then python app.py"""
import os

import db
from tests import sqlite_shim

db.connect = sqlite_shim.connect
sqlite_shim.rebuild_database()

from app import create_app  # noqa: E402

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"Demo (SQLite) running on http://127.0.0.1:{port}  -  manager@restaurant.com / Manager@123")
    create_app().run(host="127.0.0.1", port=port)
