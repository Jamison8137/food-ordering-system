"""End-to-end API tests: one test group per functional requirement of the report.
Run from the backend folder:   python -m unittest discover -s tests -t . -v
(Uses SQLite through tests/sqlite_shim.py, so no MySQL server is needed to run them.)"""
import os
import shutil
import unittest
from datetime import datetime, time, timedelta
from unittest import mock

os.environ.setdefault("SQLITE_PATH", "/tmp/food_ordering_test.db")

import db                                   # noqa: E402
import timeutil                             # noqa: E402
from tests import sqlite_shim               # noqa: E402

db.connect = sqlite_shim.connect            # swap PyMySQL for SQLite (tests only)

from app import create_app                  # noqa: E402

TEMPLATE = sqlite_shim.DB_PATH + ".template"
TODAY = timeutil.today()
TOMORROW = TODAY + timedelta(days=1)


def setUpModule():
    sqlite_shim.rebuild_database()
    shutil.copy(sqlite_shim.DB_PATH, TEMPLATE)


def at(hour, minute=0):
    """Pretend that 'now' is today at hour:minute."""
    return mock.patch.object(timeutil, "now", lambda: datetime.combine(TODAY, time(hour, minute)))


class Base(unittest.TestCase):
    def setUp(self):
        shutil.copy(TEMPLATE, sqlite_shim.DB_PATH)
        self.client = create_app().test_client()
        self.clock = at(12, 0)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.tokens = {}

    # ---- helpers
    def call(self, method, url, who=None, **kw):
        headers = {"Authorization": f"Bearer {self.login(who)}"} if who else {}
        return getattr(self.client, method)("/api" + url, headers=headers, **kw)

    def login(self, who):
        if who not in self.tokens:
            email, pw = {"manager": ("manager@restaurant.com", "Manager@123"),
                         "staff": ("staff@restaurant.com", "Staff@123"),
                         "cust": ("customer@example.com", "Customer@123"),
                         "aina": ("aina@example.com", "Customer@123"),
                         "daniel": ("daniel@example.com", "Customer@123"),
                         "super": ("superadmin@restaurant.com", "Super@123")}[who]
            r = self.client.post("/api/auth/login", json={"email": email, "password": pw})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.tokens[who] = r.get_json()["token"]
        return self.tokens[who]

    def item(self, name):
        items = self.call("get", "/menu").get_json()["items"]
        return next(i for i in items if i["name"] == name)

    def line(self, name, qty=1, **custom):
        return {"menu_item_id": self.item(name)["id"], "quantity": qty, "customization": custom}

    def slot(self, day=TOMORROW, index=0):
        slots = self.call("get", f"/slots?date={day.isoformat()}").get_json()["slots"]
        return [s for s in slots if s["available"]][index]

    def place(self, who="cust", lines=None, slot=None, **extra):
        lines = lines or [self.line("Teh Tarik", 2)]
        body = {"items": lines, "slot_id": (slot or self.slot())["id"], "order_type": "pickup", **extra}
        return self.call("post", "/orders", who, json=body)

    def pay(self, order_id, who="cust", simulate="success", method="ewallet"):
        return self.call("post", f"/orders/{order_id}/pay", who, json={"method": method, "simulate": simulate})

    def paid_order(self, who="cust", lines=None, slot=None):
        oid = self.place(who, lines, slot).get_json()["order"]["id"]
        self.assertTrue(self.pay(oid, who).get_json()["ok"])
        return oid


# ============================================================================ authentication
class TestAuth(Base):
    def test_register_and_login(self):
        r = self.client.post("/api/auth/register", json={
            "name": "New Person", "email": "New@Example.com", "phone": "012-3334444", "password": "Passw0rd1"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["user"]["email"], "new@example.com")
        r = self.client.post("/api/auth/login", json={"email": "new@example.com", "password": "Passw0rd1"})
        self.assertEqual(r.status_code, 200)

    def test_register_validation(self):
        base = {"name": "A B", "email": "a@b.com", "password": "Passw0rd1"}
        for patch, label in [({"email": "not-an-email"}, "bad email"), ({"password": "short1"}, "short pw"),
                             ({"password": "allletters"}, "no digit"), ({"name": ""}, "no name"),
                             ({"phone": "abc"}, "bad phone"), ({"email": "customer@example.com"}, "duplicate")]:
            r = self.client.post("/api/auth/register", json={**base, **patch})
            self.assertIn(r.status_code, (400, 409), label)

    def test_wrong_password_and_unknown_user_look_the_same(self):
        a = self.client.post("/api/auth/login", json={"email": "customer@example.com", "password": "wrong"})
        b = self.client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
        self.assertEqual((a.status_code, b.status_code), (401, 401))
        self.assertEqual(a.get_json(), b.get_json())

    def test_new_password_must_differ_from_current(self):
        same = self.call("put", "/auth/password", "cust",
                         json={"current_password": "Customer@123", "new_password": "Customer@123"})
        self.assertEqual(same.status_code, 400)
        ok = self.call("put", "/auth/password", "cust",
                       json={"current_password": "Customer@123", "new_password": "Customer@456"})
        self.assertEqual(ok.status_code, 200)

    def test_passwords_are_hashed(self):
        row = db.connect().cursor().execute("SELECT password_hash FROM users WHERE id=3").fetchone()
        self.assertNotIn("Customer@123", row["password_hash"])

    def test_role_based_access_control(self):
        self.assertEqual(self.call("get", "/admin/menu").status_code, 401)
        self.assertEqual(self.call("get", "/admin/menu", "cust").status_code, 403)
        self.assertEqual(self.call("get", "/staff/orders", "cust").status_code, 403)
        self.assertEqual(self.call("get", "/staff/orders", "staff").status_code, 200)
        self.assertEqual(self.call("get", "/admin/menu", "staff").status_code, 403)      # staff cannot edit menu
        self.assertEqual(self.call("get", "/admin/reports/sales", "staff").status_code, 403)
        self.assertEqual(self.call("get", "/admin/menu", "manager").status_code, 200)

    def test_tampered_token_rejected(self):
        token = self.login("cust")
        r = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}x"})
        self.assertEqual(r.status_code, 401)

    def test_profile_update(self):
        r = self.call("put", "/auth/me", "cust", json={"name": "Renamed <b>Cust</b>", "phone": "019-1112222"})
        self.assertEqual(r.get_json()["user"]["name"], "Renamed Cust")


# ============================================================================ menu & cart
class TestMenuAndCart(Base):
    def test_filters_and_search(self):
        names = lambda q: {i["name"] for i in self.call("get", "/menu" + q).get_json()["items"]}
        self.assertIn("Vegetarian Fried Rice", names("?vegetarian=1"))
        self.assertNotIn("Chicken Chop", names("?vegetarian=1"))
        self.assertNotIn("Classic Beef Burger", names("?halal=1"))
        self.assertTrue(all(n in names("?gluten_free=1") for n in ("French Fries", "Garden Salad")))
        self.assertEqual(names("?q=lava"), {"Chocolate Lava Cake"})
        cats = self.call("get", "/categories").get_json()["categories"]
        drinks = next(c for c in cats if c["name"] == "Drinks")
        self.assertTrue(all(i["category_name"] == "Drinks" for i in
                            self.call("get", f"/menu?category={drinks['id']}").get_json()["items"]))

    def test_search_is_safe_against_sql_injection(self):
        r = self.call("get", "/menu?q=' OR 1=1 --")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["items"], [])
        self.assertEqual(self.call("get", "/menu?category=1;DROP TABLE users").status_code, 400)
        self.assertEqual(self.login("cust") is not None, True)         # users table still exists

    def test_cart_price_with_customizations(self):
        extras = {e["name"]: e["id"] for e in self.call("get", "/extras").get_json()["extras"]}
        lines = [self.line("Nasi Lemak Ayam Berempah", 2, spice="Hot", extra_ids=[extras["Extra egg"]], note="no cucumber"),
                 self.line("Teh Tarik", 1)]
        r = self.call("post", "/cart/price", json={"items": lines}).get_json()
        self.assertEqual(r["lines"][0]["line_total"], 28.80)            # (12.90 + 1.50) x 2
        self.assertEqual(r["total"], 32.70)
        self.assertIn("Spice: Hot", r["lines"][0]["customization_text"])
        self.assertEqual(r["errors"], [])

    def test_cart_rejects_bad_input(self):
        bad = [{"menu_item_id": self.item("Teh Tarik")["id"], "quantity": 0},
               {"menu_item_id": self.item("Teh Tarik")["id"], "quantity": 21},
               {"menu_item_id": self.item("Teh Tarik")["id"], "quantity": "two"},
               {"menu_item_id": self.item("Teh Tarik")["id"], "quantity": 1, "customization": {"spice": "Hot"}},
               {"menu_item_id": "abc", "quantity": 1}]
        for ln in bad:
            self.assertEqual(self.call("post", "/cart/price", json={"items": [ln]}).status_code, 400, ln)

    def test_stock_limits_reported(self):
        self.call("patch", f"/admin/menu/{self.item('Teh Tarik')['id']}/stock", "manager", json={"stock_qty": 3})
        r = self.call("post", "/cart/price", json={"items": [self.line("Teh Tarik", 5)]}).get_json()
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("Only 3", r["errors"][0]["message"])


# ============================================================================ end-of-day discounts
class TestEndOfDayDiscount(Base):
    def test_no_discount_at_lunch(self):
        self.assertEqual(self.item("Grilled Salmon Rice Bowl")["discount_pct"], 0)

    def test_automatic_discount_after_threshold(self):
        with at(21, 0):
            salmon, nasi = self.item("Grilled Salmon Rice Bowl"), self.item("Nasi Lemak Ayam Berempah")
            self.assertEqual(salmon["discount_pct"], 30)
            self.assertEqual(salmon["final_price"], 15.33)
            self.assertEqual(nasi["discount_pct"], 0)                    # not perishable
            r = self.call("post", "/cart/price", json={"items": [self.line("Grilled Salmon Rice Bowl", 2)]}).get_json()
            self.assertEqual((r["total"], r["subtotal"], r["discount_total"]), (30.66, 43.80, 13.14))

    def test_manager_override_and_force_on(self):
        salmon_id = self.item("Grilled Salmon Rice Bowl")["id"]
        self.call("put", f"/admin/menu/{salmon_id}/discount", "manager", json={"discount_pct": 50})
        self.assertEqual(self.item("Grilled Salmon Rice Bowl")["final_price"], 10.95)
        self.call("put", f"/admin/menu/{salmon_id}/discount", "manager", json={"discount_pct": None})
        self.assertEqual(self.item("Grilled Salmon Rice Bowl")["discount_pct"], 0)
        rule = self.call("get", "/admin/discount-rules", "manager").get_json()["rules"][0]
        self.call("put", f"/admin/discount-rules/{rule['id']}", "manager", json={"force_on": True})
        self.assertEqual(self.item("Grilled Salmon Rice Bowl")["discount_pct"], 30)
        self.assertEqual(self.item("French Fries")["discount_pct"], 0)

    def test_discount_is_stored_on_the_order(self):
        with at(21, 0):
            oid = self.paid_order(lines=[self.line("Mango Pudding", 2)])
            order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
            self.assertEqual(order["total"], 9.66)
            self.assertEqual(order["discount_total"], 4.14)
            self.assertEqual(order["items"][0]["discount_pct"], 30)


# ============================================================================ time slots
class TestSlots(Base):
    def test_slots_listed(self):
        slots = self.call("get", f"/slots?date={TOMORROW}").get_json()["slots"]
        self.assertEqual(slots[0]["start"], "10:00")
        self.assertEqual(len(slots), 48)                                 # 10:00-22:00, 15 min each
        self.assertTrue(all(s["available"] and s["booked"] == 0 for s in slots))

    def test_today_slots_respect_lead_time(self):
        slots = self.call("get", f"/slots?date={TODAY}").get_json()["slots"]
        first_open = next(s for s in slots if s["available"])
        self.assertEqual(first_open["start"], "12:15")                   # now 12:00 + 10 min lead
        self.assertEqual(slots[0]["state"], "past")

    def test_cannot_book_beyond_a_week_or_in_the_past(self):
        self.assertEqual(self.call("get", f"/slots?date={TODAY + timedelta(days=9)}").status_code, 400)
        self.assertEqual(self.call("get", f"/slots?date={TODAY - timedelta(days=1)}").status_code, 400)
        self.assertEqual(self.call("get", "/slots?date=nonsense").status_code, 400)

    def set_capacity(self, **values):
        self.assertEqual(self.call("put", "/admin/settings", "manager", json=values).status_code, 200)

    def listed(self, slot):
        return next(s for s in self.call("get", f"/slots?date={TOMORROW}").get_json()["slots"] if s["id"] == slot["id"])

    def test_slot_shows_booked_count_and_capacity(self):
        slot = self.slot()
        for who in ("cust", "aina"):
            self.assertEqual(self.place(who, slot=slot).status_code, 201)
        listed = self.listed(slot)
        self.assertEqual((listed["state"], listed["available"], listed["booked"], listed["capacity"]), ("open", True, 2, 6))

    def test_slot_becomes_full_after_six_orders(self):
        slot = self.slot()
        for who in ("cust", "aina", "daniel", "cust", "aina", "daniel"):
            self.assertEqual(self.place(who, slot=slot).status_code, 201)
        listed = self.listed(slot)
        self.assertEqual((listed["state"], listed["available"], listed["booked"]), ("full", False, 6))
        r = self.place("cust", slot=slot)
        self.assertEqual(r.status_code, 409)
        self.assertIn("full", r.get_json()["error"].lower())

    def test_cancelling_an_order_frees_the_slot(self):
        self.set_capacity(slot_capacity=1)
        slot = self.slot()
        oid = self.place("cust", slot=slot).get_json()["order"]["id"]
        self.assertEqual(self.place("aina", slot=slot).status_code, 409)
        self.assertEqual(self.call("post", f"/orders/{oid}/cancel", "cust").status_code, 200)
        self.assertEqual(self.listed(slot)["state"], "open")
        self.assertEqual(self.place("aina", slot=slot).status_code, 201)

    def test_auto_assign_skips_full_slots(self):
        self.set_capacity(slot_capacity=1)
        first = self.slot(TODAY)
        self.assertEqual(self.place("cust", slot=first).status_code, 201)
        body = {"items": [self.line("Teh Tarik")], "order_type": "pickup"}
        order = self.call("post", "/orders", "aina", json=body).get_json()["order"]
        self.assertNotEqual(order["slot"]["id"], first["id"])

    def test_edit_into_a_full_slot_is_refused(self):
        self.set_capacity(slot_capacity=1)
        target = self.slot(index=5)
        self.paid_order("aina", slot=target)
        oid = self.paid_order()
        r = self.call("put", f"/orders/{oid}", "cust", json={"slot_id": target["id"]})
        self.assertEqual(r.status_code, 409)
        self.assertIn("full", r.get_json()["error"].lower())

    def test_slot_capacity_setting_is_validated(self):
        for bad in (0, 101, "abc"):
            self.assertEqual(self.call("put", "/admin/settings", "manager", json={"slot_capacity": bad}).status_code, 400)

    def test_auto_assign_slot_when_none_chosen(self):
        body = {"items": [self.line("Teh Tarik")], "order_type": "dine_in"}
        order = self.call("post", "/orders", "cust", json=body).get_json()["order"]
        self.assertEqual(order["slot"]["start"], "12:15")

    def test_queue_status_reflects_active_orders(self):
        self.assertEqual(self.call("get", "/queue").get_json()["estimated_wait_minutes"], 0)
        for who in ("cust", "aina", "daniel"):
            self.paid_order(who)
        q = self.call("get", "/queue").get_json()
        self.assertEqual((q["active_orders"], q["estimated_wait_minutes"]), (3, 12))   # ceil(3 x 8 / 2)


# ============================================================================ orders & payment
class TestOrdersAndPayment(Base):
    def test_full_order_lifecycle(self):
        stock_before = self.item("Teh Tarik")
        oid = self.place().get_json()["order"]["id"]
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual((order["status"], order["total"]), ("pending_payment", 7.80))
        self.assertTrue(order["order_no"].startswith("FO"))
        # kitchen does not see unpaid orders
        self.assertEqual(self.call("get", "/staff/orders", "staff").get_json()["orders"], [])
        r = self.pay(oid).get_json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["order"]["status"], "placed")
        self.assertEqual(len(self.call("get", "/staff/orders", "staff").get_json()["orders"]), 1)
        for status in ("preparing", "ready", "completed"):
            self.assertEqual(self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": status}).status_code, 200)
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual([s["status"] for s in order["status_log"]],
                         ["pending_payment", "placed", "preparing", "ready", "completed"])
        msgs = [n["message"] for n in self.call("get", "/notifications", "cust").get_json()["notifications"]]
        self.assertTrue(any("ready for pickup" in m for m in msgs))
        self.assertEqual(self.call("get", "/notifications", "cust").get_json()["unread"], 4)
        self.call("post", "/notifications/read", "cust", json={})
        self.assertEqual(self.call("get", "/notifications", "cust").get_json()["unread"], 0)
        self.assertEqual(self.item("Teh Tarik")["left"], stock_before["left"])      # stock stays consumed (58 left)

    def test_stock_reserved_on_order_and_restored_on_cancel(self):
        tid = self.item("Teh Tarik")["id"]
        stock = lambda: next(i for i in self.call("get", "/admin/menu", "manager").get_json()["items"] if i["id"] == tid)["stock_qty"]
        self.assertEqual(stock(), 60)
        oid = self.place().get_json()["order"]["id"]
        self.assertEqual(stock(), 58)
        self.call("post", f"/orders/{oid}/cancel", "cust")
        self.assertEqual(stock(), 60)

    def test_failed_payment_keeps_order_and_allows_retry_without_duplicates(self):
        oid = self.place().get_json()["order"]["id"]
        for outcome in ("decline", "timeout"):
            r = self.pay(oid, simulate=outcome)
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.get_json()["ok"])
            self.assertEqual(r.get_json()["order"]["status"], "pending_payment")
        r = self.pay(oid, method="card").get_json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["order"]["status"], "placed")
        self.assertEqual(len(self.call("get", "/orders/mine", "cust").get_json()["orders"]), 1)     # still ONE order
        statuses = [p["status"] for p in r["order"]["payments"]]
        self.assertEqual(statuses, ["failed", "failed", "success"])

    def test_cannot_pay_twice(self):
        oid = self.paid_order()
        self.assertEqual(self.pay(oid).status_code, 409)
        payments = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]["payments"]
        self.assertEqual(len(payments), 1)

    def test_cannot_pay_someone_elses_order_or_view_it(self):
        oid = self.place().get_json()["order"]["id"]
        self.assertEqual(self.pay(oid, "aina").status_code, 404)
        self.assertEqual(self.call("get", f"/orders/{oid}", "aina").status_code, 404)
        self.assertEqual(self.call("get", f"/orders/{oid}", "staff").status_code, 200)

    def test_invalid_payment_method(self):
        oid = self.place().get_json()["order"]["id"]
        self.assertEqual(self.call("post", f"/orders/{oid}/pay", "cust", json={"method": "bitcoin"}).status_code, 400)

    def test_invalid_status_transitions_blocked(self):
        oid = self.paid_order()
        r = self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "ready"})
        self.assertEqual(r.status_code, 409)                              # cannot skip 'preparing'
        self.assertEqual(self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "bogus"}).status_code, 400)

    def test_staff_cancel_refunds_and_notifies(self):
        oid = self.paid_order()
        self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "cancelled", "reason": "Out of chicken"})
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        # the payment row stays 'success'; the refund is recorded separately
        self.assertEqual((order["status"], order["payments"][0]["status"]), ("cancelled", "success"))
        self.assertEqual(order["refunds"][0]["status"], "success")

    def test_unpaid_orders_expire_and_release_stock(self):
        tid = self.item("Teh Tarik")["id"]
        oid = self.place().get_json()["order"]["id"]
        with at(12, 11):
            self.call("get", "/orders/mine", "cust")                      # any request triggers the clean-up
            mine = self.call("get", "/orders/mine", "cust").get_json()["orders"]
            self.assertEqual([o["status"] for o in mine], ["cancelled"])                     # kept, shown as Cancelled
            detail = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
            self.assertEqual(detail["cancellation"]["cancelled_by"], "system")               # the payment timer cancelled it
        items = self.call("get", "/admin/menu", "manager").get_json()["items"]
        self.assertEqual(next(i for i in items if i["id"] == tid)["stock_qty"], 60)
        self.assertEqual(self.pay(oid).status_code, 409)   # a cancelled order cannot be paid (it stays visible, so 409 instead of 404)

    def test_cannot_order_sold_out_item(self):
        tid = self.item("Teh Tarik")["id"]
        self.call("patch", f"/admin/menu/{tid}/availability", "manager", json={"is_available": False})
        self.assertFalse(self.item("Teh Tarik")["orderable"])
        r = self.place()
        self.assertEqual(r.status_code, 409)
        self.assertIn("errors", r.get_json())

    def test_last_unit_cannot_be_sold_twice(self):
        tid = self.item("Teh Tarik")["id"]
        self.call("patch", f"/admin/menu/{tid}/stock", "manager", json={"stock_qty": 2})
        self.assertEqual(self.place("cust").status_code, 201)
        self.assertEqual(self.place("aina").status_code, 409)

    def test_input_is_sanitised(self):
        r = self.place(special_instructions="<script>alert(1)</script>Extra napkins")
        self.assertEqual(r.get_json()["order"]["special_instructions"], "alert(1)Extra napkins")

    def test_kitchen_urgency_colours(self):
        oid = self.place(slot=self.slot(TODAY)).get_json()["order"]["id"]    # slot 12:15
        self.pay(oid)
        urgency = lambda: self.call("get", "/staff/orders", "staff").get_json()["orders"][0]["urgency"]
        self.assertEqual(urgency(), "green")                                  # 15 min to go
        with at(12, 10):
            self.assertEqual(urgency(), "amber")                              # 5 min to go
        with at(12, 20):
            self.assertEqual(urgency(), "red")                                # overdue

    def test_kitchen_shows_customizations(self):
        line = self.line("Nasi Lemak Ayam Berempah", 1, spice="Extra Hot", note="no peanuts")
        self.paid_order(lines=[line])
        item = self.call("get", "/staff/orders", "staff").get_json()["orders"][0]["items"][0]
        self.assertIn("Extra Hot", item["customization_text"])
        self.assertIn("no peanuts", item["customization_text"])


# ============================================================================ group ordering & bill splitting
class TestGroupOrdering(Base):
    def make_group(self, split="equal"):
        r = self.call("post", "/groups", "cust", json={"name": "Lunch crew", "split_mode": split,
                                                        "slot_id": self.slot()["id"]})
        self.assertEqual(r.status_code, 201)
        code = r.get_json()["group"]["code"]
        for who in ("aina", "daniel"):
            self.assertEqual(self.call("post", f"/groups/{code}/join", who).status_code, 200)
        return code

    def add(self, code, who, name, qty=1):
        r = self.call("post", f"/groups/{code}/items", who, json=self.line(name, qty))
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()["group"]

    def shares(self, group):
        return {m["name"]: m["share"]["amount"] for m in group["members"] if m["share"]}

    def test_shared_cart_shows_each_members_items(self):
        code = self.make_group()
        self.add(code, "cust", "Nasi Lemak Ayam Berempah")
        group = self.add(code, "aina", "Teh Tarik", 2)
        self.assertEqual(group["totals"]["total"], 20.70)
        by_name = {m["name"]: m for m in group["members"]}
        self.assertEqual(by_name["Aina Tan"]["items_total"], 7.80)
        self.assertEqual(len(group["members"]), 3)

    def test_non_members_cannot_view_and_closed_groups_cannot_be_joined(self):
        code = self.make_group()
        self.add(code, "cust", "Teh Tarik")
        self.assertEqual(self.call("get", f"/groups/{code}", "manager").status_code, 403)
        self.call("post", f"/groups/{code}/lock", "cust")
        self.assertEqual(self.call("post", f"/groups/{code}/join", "manager").status_code, 409)

    def test_equal_split_with_leftover_cents(self):
        code = self.make_group("equal")
        self.add(code, "cust", "Mineral Water")        # 2.00
        self.add(code, "aina", "Mineral Water")        # 2.00
        self.add(code, "daniel", "Teh Tarik")          # 3.90  -> 7.90 / 3 = 2.63 r 0.01
        group = self.call("post", f"/groups/{code}/lock", "cust").get_json()["group"]
        shares = self.shares(group)
        self.assertEqual(round(sum(shares.values()), 2), 7.90)
        self.assertEqual(shares["Demo Customer"], 2.64)                      # host takes the extra cent
        self.assertEqual({shares["Aina Tan"], shares["Daniel Lee"]}, {2.63})

    def test_itemized_split_and_payment_releases_order(self):
        code = self.make_group("itemized")
        self.add(code, "cust", "Nasi Lemak Ayam Berempah")        # 12.90
        self.add(code, "aina", "Chicken Chop")                    # 16.90
        group = self.call("post", f"/groups/{code}/lock", "cust").get_json()["group"]
        self.assertEqual(self.shares(group), {"Demo Customer": 12.90, "Aina Tan": 16.90})
        oid = group["order"]["id"]
        self.assertEqual(group["order"]["status"], "pending_payment")
        # Daniel ordered nothing -> nothing to pay
        self.assertEqual(self.call("post", f"/groups/{code}/pay", "daniel", json={"method": "card"}).status_code, 409)
        # Aina's payment fails, then succeeds
        r = self.call("post", f"/groups/{code}/pay", "aina", json={"method": "card", "simulate": "decline"}).get_json()
        self.assertFalse(r["ok"])
        r = self.call("post", f"/groups/{code}/pay", "aina", json={"method": "card"}).get_json()
        self.assertTrue(r["ok"])
        self.assertEqual(self.call("get", f"/orders/{oid}", "cust").get_json()["order"]["status"], "pending_payment")
        self.assertEqual(self.call("get", "/staff/orders", "staff").get_json()["orders"], [])
        # a share cannot be paid twice
        self.assertEqual(self.call("post", f"/groups/{code}/pay", "aina", json={"method": "card"}).status_code, 409)
        # host pays -> everyone has paid -> order goes to the kitchen
        r = self.call("post", f"/groups/{code}/pay", "cust", json={"method": "ewallet"}).get_json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["group"]["order"]["status"], "placed")
        self.assertEqual(len(self.call("get", "/staff/orders", "staff").get_json()["orders"]), 1)
        # members see the group order in their own order list and get notified
        self.assertEqual(len(self.call("get", "/orders/mine", "aina").get_json()["orders"]), 1)
        self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "preparing"})
        self.assertTrue(any("being prepared" in n["message"] for n in
                            self.call("get", "/notifications", "aina").get_json()["notifications"]))

    def test_only_host_can_lock_and_edit_open_cart_rules(self):
        code = self.make_group()
        self.add(code, "aina", "Teh Tarik")
        self.assertEqual(self.call("post", f"/groups/{code}/lock", "aina").status_code, 403)
        self.assertEqual(self.call("put", f"/groups/{code}", "aina", json={"split_mode": "itemized"}).status_code, 403)
        group = self.call("get", f"/groups/{code}", "aina").get_json()["group"]
        item_id = group["members"][1]["lines"][0]["id"]
        self.assertEqual(self.call("put", f"/groups/{code}/items/{item_id}", "daniel", json={"quantity": 3}).status_code, 403)
        self.assertEqual(self.call("put", f"/groups/{code}/items/{item_id}", "aina", json={"quantity": 3}).status_code, 200)
        self.assertEqual(self.call("delete", f"/groups/{code}/items/{item_id}", "cust").status_code, 200)   # host may remove

    def test_empty_group_cannot_be_locked(self):
        code = self.make_group()
        self.assertEqual(self.call("post", f"/groups/{code}/lock", "cust").status_code, 400)

    def test_host_can_cancel_before_anyone_pays(self):
        code = self.make_group()
        self.add(code, "aina", "Teh Tarik", 2)
        self.call("post", f"/groups/{code}/lock", "cust")
        r = self.call("post", f"/groups/{code}/cancel", "cust").get_json()["group"]
        self.assertEqual(r["status"], "cancelled")
        items = self.call("get", "/admin/menu", "manager").get_json()["items"]
        self.assertEqual(next(i for i in items if i["name"] == "Teh Tarik")["stock_qty"], 60)    # stock released

    def test_host_cannot_cancel_after_a_member_paid(self):
        code = self.make_group()
        self.add(code, "aina", "Teh Tarik")
        self.call("post", f"/groups/{code}/lock", "cust")
        self.call("post", f"/groups/{code}/pay", "aina", json={"method": "card"})
        self.assertEqual(self.call("post", f"/groups/{code}/cancel", "cust").status_code, 409)


# ============================================================================ reports
class TestReports(Base):
    def setUp(self):
        super().setUp()
        self.o1 = self.paid_order("cust", [self.line("Nasi Lemak Ayam Berempah", 2), self.line("Teh Tarik", 2)])
        with at(18, 30):
            self.o2 = self.paid_order("aina", [self.line("Chicken Chop", 1)])
        self.o3 = self.place("daniel").get_json()["order"]["id"]                      # unpaid -> excluded
        self.o4 = self.paid_order("daniel", [self.line("Mineral Water", 1)])
        self.call("put", f"/staff/orders/{self.o4}/status", "staff",
                  json={"status": "cancelled", "reason": "Test cancel"})                              # excluded

    def report(self, period="daily"):
        return self.call("get", f"/admin/reports/sales?period={period}&date={TODAY}", "manager").get_json()["report"]

    def test_totals_only_count_paid_orders(self):
        r = self.report()
        self.assertEqual(r["order_count"], 2)
        self.assertEqual(r["gross_sales"], round(25.80 + 7.80 + 16.90, 2))      # 50.50
        self.assertEqual(r["average_order_value"], 25.25)

    def test_top_items_and_peak_hours(self):
        r = self.report()
        self.assertEqual(r["top_items"][0]["name"], "Nasi Lemak Ayam Berempah")
        self.assertEqual(r["top_items"][0]["quantity"], 2)
        self.assertEqual({h["hour"] for h in r["by_hour"]}, {"12:00", "18:00"})
        self.assertEqual(r["peak_hour"], "12:00")

    def test_weekly_and_monthly_ranges(self):
        w, m = self.report("weekly"), self.report("monthly")
        self.assertEqual(len(w["trend"]), 7)
        self.assertEqual(datetime.fromisoformat(w["start"]).weekday(), 0)
        self.assertEqual(m["start"], TODAY.replace(day=1).isoformat())
        self.assertEqual((w["order_count"], m["order_count"]), (2, 2))
        self.assertEqual(self.call("get", "/admin/reports/sales?period=yearly", "manager").status_code, 400)

    def test_empty_day_has_zero_sales(self):
        r = self.call("get", f"/admin/reports/sales?period=daily&date={TOMORROW + timedelta(days=30)}", "manager").get_json()["report"]
        self.assertEqual((r["order_count"], r["gross_sales"], r["average_order_value"]), (0, 0, 0))

    def test_csv_export(self):
        r = self.call("get", f"/admin/reports/export?period=daily&date={TODAY}&format=csv", "manager")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r.content_type)
        text = r.get_data(as_text=True)
        self.assertIn("Gross sales (RM),50.50", text)
        self.assertIn("Nasi Lemak Ayam Berempah", text)
        self.assertIn("attachment", r.headers["Content-Disposition"])

    def test_pdf_export(self):
        r = self.call("get", f"/admin/reports/export?period=weekly&date={TODAY}&format=pdf", "manager")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content_type, "application/pdf")
        self.assertTrue(r.get_data().startswith(b"%PDF"))

    def test_dashboard(self):
        d = self.call("get", "/admin/dashboard", "manager").get_json()
        self.assertEqual(d["today"]["order_count"], 2)
        self.assertEqual(len(d["trend"]), 7)
        self.assertEqual(d["trend"][-1]["sales"], 50.50)


# ============================================================================ manager tools
class TestManagerTools(Base):
    def new_item(self, **over):
        cat = self.call("get", "/categories").get_json()["categories"][0]["id"]
        body = {"name": "Satay Set", "category_id": cat, "price": "14.50", "stock_qty": 12, "description": "10 sticks",
                "is_perishable": True, "allergens": "Peanuts", **over}
        return self.call("post", "/admin/menu", "manager", json=body)

    def test_menu_crud(self):
        r = self.new_item()
        self.assertEqual(r.status_code, 201)
        item = r.get_json()["item"]
        self.assertEqual((item["price"], item["stock_qty"], item["is_perishable"]), (14.5, 12, True))
        self.assertEqual(self.item("Satay Set")["id"], item["id"])                       # visible to customers
        r = self.call("put", f"/admin/menu/{item['id']}", "manager", json={"price": 15.0, "name": "Satay Set Large"})
        self.assertEqual((r.get_json()["item"]["price"], r.get_json()["item"]["name"]), (15.0, "Satay Set Large"))
        self.assertEqual(self.call("delete", f"/admin/menu/{item['id']}", "manager").status_code, 200)
        names = {i["name"] for i in self.call("get", "/menu").get_json()["items"]}
        self.assertNotIn("Satay Set Large", names)
        self.assertEqual(self.call("get", f"/menu/{item['id']}").status_code, 404)

    def test_menu_validation(self):
        for over in ({"price": "-5"}, {"price": "abc"}, {"name": ""}, {"category_id": 999}, {"stock_qty": -1},
                     {"image_url": "javascript:alert(1)"}):
            self.assertEqual(self.new_item(**over).status_code, 400, over)

    def test_deleted_item_keeps_order_history(self):
        oid = self.paid_order(lines=[self.line("Teh Tarik")])
        self.call("delete", f"/admin/menu/{self.item('Teh Tarik')['id']}", "manager")
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual(order["items"][0]["name"], "Teh Tarik")

    def test_availability_toggle_and_stock_adjustment(self):
        tid = self.item("Teh Tarik")["id"]
        self.call("patch", f"/admin/menu/{tid}/availability", "manager", json={"is_available": False})
        self.assertEqual(self.item("Teh Tarik")["availability"], "Sold out")
        self.call("patch", f"/admin/menu/{tid}/availability", "manager", json={"is_available": True})
        self.assertEqual(self.item("Teh Tarik")["availability"], "In stock")
        r = self.call("patch", f"/admin/menu/{tid}/stock", "manager", json={"delta": -58})
        self.assertEqual(r.get_json()["item"]["stock_qty"], 2)
        self.assertTrue(r.get_json()["item"]["low_stock"])
        self.assertEqual(self.item("Teh Tarik")["left"], 2)
        self.assertEqual(self.call("patch", f"/admin/menu/{tid}/stock", "manager", json={"delta": -5}).status_code, 400)
        low = self.call("get", "/admin/dashboard", "manager").get_json()["low_stock"]
        self.assertIn("Teh Tarik", [i["name"] for i in low])

    def test_zero_stock_means_sold_out(self):
        tid = self.item("Teh Tarik")["id"]
        self.call("patch", f"/admin/menu/{tid}/stock", "manager", json={"stock_qty": 0})
        self.assertFalse(self.item("Teh Tarik")["orderable"])

    def test_category_and_extras_management(self):
        r = self.call("post", "/admin/categories", "manager", json={"name": "Specials", "sort_order": 5})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.call("post", "/admin/categories", "manager", json={"name": "Specials"}).status_code, 409)
        cid = r.get_json()["category"]["id"]
        self.assertEqual(self.call("delete", f"/admin/categories/{cid}", "manager").status_code, 200)
        mains = next(c for c in self.call("get", "/categories").get_json()["categories"] if c["name"] == "Mains")
        self.assertEqual(self.call("delete", f"/admin/categories/{mains['id']}", "manager").status_code, 409)
        r = self.call("post", "/admin/extras", "manager", json={"name": "Extra bacon", "price": 3})
        self.assertIn("Extra bacon", [e["name"] for e in r.get_json()["extras"]])

    def test_settings_validation_and_effect(self):
        self.assertEqual(self.call("put", "/admin/settings", "manager", json={"open_time": "23:00"}).status_code, 400)
        self.assertEqual(self.call("put", "/admin/settings", "manager", json={"slot_minutes": 30}).status_code, 200)
        self.assertEqual(len(self.call("get", f"/slots?date={TOMORROW}").get_json()["slots"]), 24)

    def test_create_staff_account(self):
        r = self.call("post", "/admin/users", "manager", json={"name": "New Cook", "email": "cook@restaurant.com",
                                                                "password": "Cook1234", "role": "staff"})
        self.assertEqual(r.status_code, 201)
        r = self.client.post("/api/auth/login", json={"email": "cook@restaurant.com", "password": "Cook1234"})
        self.assertEqual(r.get_json()["user"]["role"], "staff")

    def test_manager_edits_and_deletes_staff_but_not_managers(self):
        made = self.call("post", "/admin/users", "manager", json={"name": "Cook", "email": "cook@restaurant.com",
                                                                  "password": "Cook1234", "role": "staff"}).get_json()["user"]
        r = self.call("put", f"/admin/users/{made['id']}", "manager", json={"name": "Head Cook", "password": "Newpass99"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.post("/api/auth/login", json={"email": "cook@restaurant.com", "password": "Newpass99"}).status_code, 200)
        self.assertEqual(self.call("delete", f"/admin/users/{made['id']}", "manager").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/login", json={"email": "cook@restaurant.com", "password": "Newpass99"}).status_code, 401)
        users = self.call("get", "/admin/users", "manager").get_json()["users"]
        mgr = next(u for u in users if u["role"] == "manager")
        self.assertFalse(mgr["can_manage"])                                       # own account
        # a manager cannot create or promote managers
        self.assertEqual(self.call("post", "/admin/users", "manager", json={"name": "M2", "email": "m2@restaurant.com",
                                                                            "password": "Pass1234", "role": "manager"}).status_code, 403)

    def test_only_superadmin_deletes_managers(self):
        made = self.call("post", "/admin/users", "super", json={"name": "M2", "email": "m2@restaurant.com",
                                                                "password": "Pass1234", "role": "manager"})
        self.assertEqual(made.status_code, 201)
        uid = made.get_json()["user"]["id"]
        self.assertEqual(self.call("delete", f"/admin/users/{uid}", "manager").status_code, 403)
        self.assertEqual(self.call("delete", f"/admin/users/{uid}", "super").status_code, 200)
        users = self.call("get", "/admin/users", "super").get_json()["users"]
        self.assertNotIn("m2@restaurant.com", [u["email"] for u in users])
        sid = next(u["id"] for u in users if u["role"] == "superadmin")
        self.assertEqual(self.call("delete", f"/admin/users/{sid}", "super").status_code, 403)    # not even themselves
        self.assertEqual(self.call("get", "/admin/dashboard", "super").status_code, 200)         # superadmin can do manager work

    def test_customer_deletes_own_account(self):
        self.assertEqual(self.call("delete", "/auth/me", "aina", json={"password": "wrong"}).status_code, 403)
        self.assertEqual(self.call("delete", "/auth/me", "aina", json={"password": "Customer@123"}).status_code, 200)
        self.assertEqual(self.client.post("/api/auth/login", json={"email": "aina@example.com",
                                                                   "password": "Customer@123"}).status_code, 401)
        self.assertEqual(self.call("delete", "/auth/me", "staff", json={"password": "Staff@123"}).status_code, 403)

    def test_account_with_history_is_anonymised_and_blocked_while_order_in_progress(self):
        oid = self.place().get_json()["order"]["id"]
        self.assertEqual(self.pay(oid).status_code, 200)
        self.assertEqual(self.call("delete", "/auth/me", "cust", json={"password": "Customer@123"}).status_code, 409)
        self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "preparing"})
        self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "ready"})
        self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": "completed"})
        r = self.call("delete", "/auth/me", "cust", json={"password": "Customer@123"})
        self.assertEqual((r.status_code, r.get_json()["result"]), (200, "anonymised"))
        shown = self.call("get", f"/orders/{oid}", "manager").get_json()["order"]
        self.assertEqual(shown["customer"]["name"], "Deleted user")               # receipt and reports stay intact

    def test_cancelled_orders_stay_visible_with_their_history(self):
        first = self.place().get_json()["order"]
        self.call("post", f"/orders/{first['id']}/cancel", "cust")
        shown = self.call("get", f"/orders/{first['id']}", "cust").get_json()["order"]       # no longer deleted
        self.assertEqual((shown["status"], shown["cancellation"]["cancelled_by"]), ("cancelled", "customer"))
        for _ in range(2):                                                                   # repeated place + cancel
            oid = self.place().get_json()["order"]["id"]
            self.call("post", f"/orders/{oid}/cancel", "cust")
        paid = self.place().get_json()["order"]["id"]
        self.pay(paid)
        self.call("put", f"/staff/orders/{paid}/status", "staff", json={"status": "cancelled", "reason": "Kitchen closed"})
        mine = self.call("get", "/orders/mine", "cust").get_json()["orders"]
        self.assertEqual([o["status"] for o in mine], ["cancelled"] * 4)                    # every cancelled order is kept

    def test_extra_can_be_deleted(self):
        extras = self.call("get", "/admin/extras", "manager").get_json()["extras"]
        gone = extras[0]["id"]
        r = self.call("delete", f"/admin/extras/{gone}", "manager")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(gone, [e["id"] for e in r.get_json()["extras"]])
        self.assertEqual(self.call("delete", f"/admin/extras/{gone}", "manager").status_code, 404)
        self.assertEqual(self.call("delete", f"/admin/extras/{gone}", "cust").status_code, 403)

    def test_kitchen_staff_cannot_order(self):
        body = {"items": [self.line("Teh Tarik")], "order_type": "dine_in"}
        self.assertEqual(self.call("post", "/orders", "staff", json=body).status_code, 403)
        self.assertEqual(self.call("get", "/orders/mine", "staff").status_code, 403)
        self.assertEqual(self.call("post", "/groups", "staff", json={}).status_code, 403)
        self.assertEqual(self.call("post", "/orders", "manager", json=body).status_code, 201)     # managers still can

    def test_image_upload_checks_real_content(self):
        import io
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
        r = self.call("post", "/admin/upload", "manager", data={"image": (io.BytesIO(png), "dish.png")},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201)
        url = r.get_json()["url"]
        self.assertTrue(url.startswith("/uploads/"))
        self.assertEqual(self.client.get(url).status_code, 200)
        os.remove(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads", url.split("/")[-1]))
        fake = self.call("post", "/admin/upload", "manager", data={"image": (io.BytesIO(b"<?php evil ?>"), "evil.png")},
                         content_type="multipart/form-data")
        self.assertEqual(fake.status_code, 400)
        exe = self.call("post", "/admin/upload", "manager", data={"image": (io.BytesIO(png), "evil.exe")},
                        content_type="multipart/form-data")
        self.assertEqual(exe.status_code, 400)


class TestPlumbing(Base):
    def test_unknown_api_route_is_json_404(self):
        r = self.client.get("/api/does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.get_json())

    def test_bad_json_body(self):
        r = self.client.post("/api/auth/login", data="not json", content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_failed_request_rolls_back_everything(self):
        # a rejected order must not leave stock reserved behind
        tid = self.item("Teh Tarik")["id"]
        self.call("patch", f"/admin/menu/{tid}/stock", "manager", json={"stock_qty": 5})
        lines = [self.line("Teh Tarik", 2), {"menu_item_id": 999999, "quantity": 1}]
        self.assertEqual(self.place(lines=lines).status_code, 409)
        items = self.call("get", "/admin/menu", "manager").get_json()["items"]
        self.assertEqual(next(i for i in items if i["id"] == tid)["stock_qty"], 5)


if __name__ == "__main__":
    unittest.main()
