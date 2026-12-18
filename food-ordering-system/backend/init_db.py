"""Create the MySQL database, tables and demo data.

    python init_db.py            create database + tables + demo data (skips if already there)
    python init_db.py --reset    DROP all tables first and rebuild everything
"""
import os
import re
import sys
from datetime import date, timedelta

import timeutil
from config import Config
from security import hash_password

SCHEMA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database", "schema.sql")
TABLES = ["menu_item_inventory", "inventory_items", "sales_reports", "payment_voids", "refunds",
          "order_modifications", "order_cancellations", "notifications", "order_status_log", "group_shares", "payments", "order_items", "orders",
          "group_items", "group_members", "group_orders", "time_slots", "settings", "discount_rules",
          "menu_items", "extras", "categories", "users"]

SUPERADMIN = ("Super Admin", "superadmin@restaurant.com", "Super@123", "superadmin")
DEMO_USERS = [
    ("Restaurant Manager", "manager@restaurant.com", "Manager@123", "manager"),
    ("Kitchen Staff", "staff@restaurant.com", "Staff@123", "staff"),
    ("Demo Customer", "customer@example.com", "Customer@123", "customer"),
    ("Aina Tan", "aina@example.com", "Customer@123", "customer"),
    ("Daniel Lee", "daniel@example.com", "Customer@123", "customer"),
    SUPERADMIN,                                       # last, so the other demo accounts keep their ids
]
CATEGORIES = [("Mains", 1), ("Side Dishes", 2), ("Drinks", 3), ("Desserts", 4)]
EXTRAS = [("Extra egg", 1.50), ("Extra cheese", 2.00), ("Extra sauce", 0.50), ("Extra rice", 1.50), ("Add chicken", 3.50)]
# name, category, price, description, stock, perishable, veg, halal, gluten_free, spice, allergens
MENU = [
    ("Nasi Lemak Ayam Berempah", "Mains", 12.90, "Coconut rice, spiced fried chicken, sambal, egg, peanuts and cucumber.", 40, 0, 0, 1, 0, 1, "Egg, Peanuts"),
    ("Chicken Chop", "Mains", 16.90, "Crispy chicken chop with black pepper sauce, coleslaw and fries.", 30, 0, 0, 1, 0, 0, "Gluten, Egg"),
    ("Mee Goreng Mamak", "Mains", 10.90, "Wok-fried yellow noodles, tofu, egg and bean sprouts.", 35, 0, 0, 1, 0, 1, "Gluten, Egg, Soy"),
    ("Vegetarian Fried Rice", "Mains", 11.90, "Garlic fried rice with mixed vegetables and tofu.", 25, 0, 1, 1, 1, 0, "Soy"),
    ("Grilled Salmon Rice Bowl", "Mains", 21.90, "Teriyaki glazed salmon, steamed rice and greens.", 15, 1, 0, 1, 0, 0, "Fish, Soy"),
    ("Classic Beef Burger", "Mains", 15.90, "Beef patty, cheddar, lettuce, tomato and house sauce.", 25, 0, 0, 0, 0, 0, "Gluten, Dairy, Egg"),
    ("French Fries", "Side Dishes", 6.90, "Golden crispy fries with chilli dip.", 50, 0, 1, 1, 1, 0, ""),
    ("Crispy Chicken Wings", "Side Dishes", 9.90, "Six wings tossed in honey soy glaze.", 30, 1, 0, 1, 0, 1, "Soy"),
    ("Garden Salad", "Side Dishes", 7.90, "Fresh greens, cherry tomato and sesame dressing.", 20, 1, 1, 1, 1, 0, "Sesame"),
    ("Iced Lemon Tea", "Drinks", 4.50, "Black tea, fresh lemon and ice.", 60, 0, 1, 1, 1, 0, ""),
    ("Teh Tarik", "Drinks", 3.90, "Pulled milk tea.", 60, 0, 1, 1, 1, 0, "Dairy"),
    ("Fresh Orange Juice", "Drinks", 6.50, "Squeezed to order.", 25, 1, 1, 1, 1, 0, ""),
    ("Mineral Water", "Drinks", 2.00, "500 ml bottle.", 80, 0, 1, 1, 1, 0, ""),
    ("Chocolate Lava Cake", "Desserts", 9.90, "Warm cake with a molten dark chocolate centre.", 15, 1, 1, 1, 0, 0, "Gluten, Egg, Dairy"),
    ("Mango Pudding", "Desserts", 6.90, "Silky mango pudding with evaporated milk.", 18, 1, 1, 1, 1, 0, "Dairy"),
    ("Vanilla Ice Cream", "Desserts", 4.90, "Two scoops of vanilla ice cream.", 40, 0, 1, 1, 1, 0, "Dairy"),
]


def _statements(sql):
    sql = re.sub(r"--.*", "", sql)
    return [s.strip() for s in sql.split(";") if s.strip()]


def create_schema(cur):
    for stmt in _statements(open(SCHEMA_FILE, encoding="utf-8").read()):
        cur.execute(stmt)


def seed(cur):
    now = timeutil.now()
    for name, email, pw, role in DEMO_USERS:
        cur.execute("INSERT INTO users (name, email, phone, password_hash, role, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                    (name, email, "012-3456789", hash_password(pw), role, now))
    for name, order in CATEGORIES:
        cur.execute("INSERT INTO categories (name, sort_order) VALUES (%s,%s)", (name, order))
    cur.execute("SELECT id, name FROM categories")
    cat_ids = {r["name"]: r["id"] for r in cur.fetchall()}
    for name, price in EXTRAS:
        cur.execute("INSERT INTO extras (name, price, is_active) VALUES (%s,%s,1)", (name, price))
    for (name, cat, price, desc, stock, perish, veg, halal, gf, spice, allergens) in MENU:
        cur.execute(
            "INSERT INTO menu_items (category_id, name, description, price, is_available, stock_qty, is_perishable,"
            " is_vegetarian, is_halal, is_gluten_free, has_spice_option, allergens, created_at, updated_at)"
            " VALUES (%s,%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (cat_ids[cat], name, desc, price, stock, perish, veg, halal, gf, spice, allergens or None, now, now))
    # End-of-day rule: perishable items drop 30% from 20:30 until closing
    cur.execute("INSERT INTO discount_rules (name, start_time, end_time, discount_pct, is_active, force_on) "
                "VALUES (%s,%s,%s,%s,1,0)", ("End-of-day perishable discount", "20:30", "23:59", 30))


def ensure_superadmin(cur):
    """Databases created before the superadmin role existed get the account added without a reset."""
    name, email, pw, role = SUPERADMIN
    cur.execute("SELECT id FROM users WHERE role=%s LIMIT 1", (role,))
    if cur.fetchone():
        return False
    cur.execute("SELECT id FROM users WHERE email=%s", (email,))
    if cur.fetchone():
        return False
    cur.execute("INSERT INTO users (name, email, phone, password_hash, role, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                (name, email, "012-3456789", hash_password(pw), role, timeutil.now()))
    return True


def ensure_demo_inventory(cur):
    """Give the Inventory screen something to show. Runs only while the inventory table is empty, so it works
    on both a fresh database and an older one that was upgraded with `python init_db.py` (no --reset)."""
    cur.execute("SELECT COUNT(*) AS n FROM inventory_items")
    if cur.fetchone()["n"]:
        return False
    today = date.today()
    rows = [  # name, category, quantity, unit, reorder level, received, expiry (days from today), perishable, usage per item
        ("Fresh chicken", "Meat", 12, "kg", 5, -2, 3, 1, 0.2),
        ("Jasmine rice", "Dry goods", 40, "kg", 10, -20, 300, 0, 0.15),
        ("Fresh milk", "Dairy", 3, "litre", 5, -4, 1, 1, 0.05),
        ("Cooking oil", "Dry goods", 20, "litre", 6, -10, 200, 0, 0),
        ("Salmon fillet", "Seafood", 6, "kg", 3, -1, -1, 1, 0),
    ]
    for name, cat, qty, unit, reorder, got, exp, per, use in rows:
        cur.execute("INSERT INTO inventory_items (name, category, quantity, unit, reorder_level, received_date, "
                    "expiry_date, is_perishable, usage_per_item, created_at, updated_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW(),NOW())",
                    (name, cat, qty, unit, reorder, today + timedelta(days=got), today + timedelta(days=exp), per, use))
    return True


def main():
    import pymysql
    from pymysql.cursors import DictCursor
    reset = "--reset" in sys.argv
    server = pymysql.connect(host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
                             password=Config.DB_PASSWORD, charset="utf8mb4", autocommit=True)
    with server.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{Config.DB_NAME}` CHARACTER SET utf8mb4 "
                    f"COLLATE utf8mb4_unicode_ci")
    server.close()
    conn = pymysql.connect(host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER, password=Config.DB_PASSWORD,
                           database=Config.DB_NAME, charset="utf8mb4", cursorclass=DictCursor, autocommit=False)
    cur = conn.cursor()
    if reset:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for table in TABLES:
            cur.execute(f"DROP TABLE IF EXISTS `{table}`")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
        print("Dropped existing tables.")
    create_schema(cur)
    cur.execute("SELECT COUNT(*) AS n FROM users")
    if cur.fetchone()["n"] == 0:
        seed(cur)
        print("Demo data created.")
    else:
        print("Database already has data - skipped demo data (use --reset to start over).")
        if ensure_superadmin(cur):
            print("Added the superadmin account (superadmin@restaurant.com).")
    if ensure_demo_inventory(cur):
        print("Added demo inventory items.")
    conn.commit()
    conn.close()
    print("\nDatabase ready. Demo logins:")
    for name, email, pw, role in DEMO_USERS[:3] + [SUPERADMIN]:
        print(f"  {role:9s} {email:26s} {pw}")


if __name__ == "__main__":
    main()
