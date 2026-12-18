"""MySQL access (PyMySQL). One connection per request, one transaction per request:
committed when the response is 2xx/3xx, rolled back on any error response."""
from flask import g

from config import Config


def connect():
    import pymysql
    from pymysql.cursors import DictCursor
    return pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME,
        charset="utf8mb4", cursorclass=DictCursor, autocommit=False,
    )


def get_conn():
    if "db" not in g:
        g.db = connect()                 # looked up at call time, so tests can patch db.connect
    return g.db


def query_all(sql, params=()):
    cur = get_conn().cursor()
    try:
        cur.execute(sql, tuple(params))
        return list(cur.fetchall())
    finally:
        cur.close()


def query_one(sql, params=()):
    rows = query_all(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    """Run INSERT/UPDATE/DELETE. Returns the new row id (inserts)."""
    cur = get_conn().cursor()
    try:
        cur.execute(sql, tuple(params))
        return cur.lastrowid
    finally:
        cur.close()


def execute_count(sql, params=()):
    """Run UPDATE/DELETE and return how many rows were changed."""
    cur = get_conn().cursor()
    try:
        cur.execute(sql, tuple(params))
        return cur.rowcount
    finally:
        cur.close()


def in_clause(n):
    return ",".join(["%s"] * n)


def finish_request(commit):
    conn = g.pop("db", None)
    if conn is None:
        return
    try:
        conn.commit() if commit else conn.rollback()
    finally:
        conn.close()
