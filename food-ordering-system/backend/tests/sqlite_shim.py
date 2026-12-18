"""TEST-ONLY adapter: lets the test-suite run the real application code against SQLite when no MySQL
server is available. It translates the few MySQL-isms we use (placeholders, DDL, FOR UPDATE).
Production always uses PyMySQL - see db.py."""
import os
import re
import sqlite3
from datetime import date, datetime
from decimal import Decimal

sqlite3.register_adapter(datetime, lambda d: d.isoformat(" "))
sqlite3.register_adapter(date, lambda d: d.isoformat())
sqlite3.register_adapter(Decimal, float)
sqlite3.register_converter("DATETIME", lambda b: datetime.fromisoformat(b.decode()))
sqlite3.register_converter("DATE", lambda b: date.fromisoformat(b.decode()))

DB_PATH = os.environ.get("SQLITE_PATH", "/tmp/food_ordering_test.db")


def translate_sql(sql):
    sql = sql.replace("%s", "?")
    return re.sub(r"\s+FOR UPDATE\b", "", sql, flags=re.I)


def translate_ddl(sql):
    sql = re.sub(r"\)\s*ENGINE=[^;]*", ")", sql)
    sql = sql.replace("INT AUTO_INCREMENT PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
    sql = re.sub(r",\s*INDEX\s+\w+\s*\([^)]*\)", "", sql)
    return sql


class Cursor:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql, params=()):
        text = translate_ddl(sql) if sql.lstrip().upper().startswith("CREATE TABLE") else translate_sql(sql)
        self.raw.execute(text, params)
        return self

    def fetchall(self):
        return self.raw.fetchall()

    def fetchone(self):
        return self.raw.fetchone()

    @property
    def lastrowid(self):
        return self.raw.lastrowid

    @property
    def rowcount(self):
        return self.raw.rowcount

    def close(self):
        self.raw.close()


class Connection:
    def __init__(self):
        self.raw = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES, timeout=30)
        self.raw.row_factory = lambda cur, row: {d[0]: v for d, v in zip(cur.description, row)}
        self.raw.execute("PRAGMA foreign_keys=ON")

    def cursor(self):
        return Cursor(self.raw.cursor())

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def connect():
    return Connection()


def rebuild_database():
    """Fresh database file with the real schema.sql and the real demo data."""
    import init_db
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = connect()
    cur = conn.cursor()
    init_db.create_schema(cur)
    init_db.seed(cur)
    conn.commit()
    conn.close()
