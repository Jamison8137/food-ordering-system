"""Module 3 (Menu Browsing & Pre-Ordering): edit a pre-order, cancel with refund, cancellation reasons,
dine-in table capacity and the modification history.
Run:  python -m unittest tests.test_preorder -v"""
import unittest

import db
from app import create_app
from services import orders as order_service
from services import refunds
from tests.test_api import TODAY, TOMORROW, Base, at, setUpModule  # noqa: F401  (setUpModule builds the test database)

EDIT_OK = "Pre-order Updated \u2013 Your pre-order has been successfully updated."
CANCEL_OK = "Order Cancelled \u2013 Your order has been successfully cancelled. Your refund is being processed."
REFUND_OK = "Refund Successful \u2013 Your refund has been successfully processed."


class PreOrderBase(Base):
    def edit(self, oid, who="cust", **body):
        return self.call("put", f"/orders/{oid}", who, json=body)

    def cancel(self, oid, who="cust", **body):
        return self.call("post", f"/orders/{oid}/cancel", who, json=body)

    def order(self, oid, who="cust"):
        return self.call("get", f"/orders/{oid}", who).get_json()["order"]

    def move(self, oid, status, **extra):
        return self.call("put", f"/staff/orders/{oid}/status", "staff", json={"status": status, **extra})

    def set_setting(self, **values):
        r = self.call("put", "/admin/settings", "manager", json=values)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def dine_in(self, who, slot):
        body = {"items": [self.line("Teh Tarik")], "slot_id": slot["id"], "order_type": "dine_in"}
        return self.call("post", "/orders", who, json=body)


# ============================================================================ edit a pre-order
class TestEditPreOrder(PreOrderBase):
    def test_edit_slot_type_and_instructions_with_exact_message(self):
        oid = self.paid_order()
        new_slot = self.slot(index=3)
        r = self.edit(oid, slot_id=new_slot["id"], order_type="dine_in", special_instructions="Window seat please")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertEqual(body["message"], EDIT_OK)
        self.assertEqual(sorted(body["changed"]), ["order_type", "special_instructions", "time_slot"])
        order = body["order"]
        self.assertEqual((order["order_type"], order["special_instructions"], order["slot"]["id"]),
                         ("dine_in", "Window seat please", new_slot["id"]))
        self.assertEqual(order["status"], "placed")                      # still paid and in the kitchen queue

    def test_modification_history_records_old_and_new_values(self):
        oid = self.paid_order()
        old = self.order(oid)["slot"]
        new_slot = self.slot(index=2)
        self.edit(oid, slot_id=new_slot["id"], order_type="dine_in")
        mods = {m["field"]: m for m in self.order(oid)["modifications"]}
        self.assertEqual(set(mods), {"time_slot", "order_type"})
        self.assertEqual(mods["order_type"]["old_value"], "pickup")
        self.assertEqual(mods["order_type"]["new_value"], "dine_in")
        self.assertEqual(mods["time_slot"]["old_value"], f"{old['date']} {old['start']}-{old['end']}")
        self.assertEqual(mods["time_slot"]["new_value"], f"{new_slot['date']} {new_slot['start']}-{new_slot['end']}")
        self.assertEqual(mods["order_type"]["changed_by_name"], "Demo Customer")
        self.assertTrue(mods["order_type"]["changed_at"])                # date and time of the change

    def test_each_edit_adds_to_the_history(self):
        oid = self.paid_order()
        self.edit(oid, special_instructions="No ice")
        self.edit(oid, special_instructions="No ice, extra straw")
        notes = [m for m in self.order(oid)["modifications"] if m["field"] == "special_instructions"]
        self.assertEqual([(m["old_value"], m["new_value"]) for m in notes],
                         [("", "No ice"), ("No ice", "No ice, extra straw")])

    def test_changing_slot_releases_the_old_slot(self):
        oid = self.paid_order()
        old = self.order(oid)["slot"]
        booked = lambda sid: next(s for s in self.call("get", f"/slots?date={TOMORROW}").get_json()["slots"]
                                  if s["id"] == sid)["booked"]
        new_slot = self.slot(index=5)
        self.assertEqual((booked(old["id"]), booked(new_slot["id"])), (1, 0))
        self.edit(oid, slot_id=new_slot["id"])
        self.assertEqual((booked(old["id"]), booked(new_slot["id"])), (0, 1))

    def test_edit_is_only_allowed_while_placed(self):
        pending = self.place().get_json()["order"]["id"]
        r = self.edit(pending, special_instructions="x")
        self.assertEqual(r.status_code, 409)
        self.assertIn("waiting for payment", r.get_json()["error"])
        blocked = {"preparing": "started preparing", "ready": "already ready", "completed": "completed"}
        oid = self.paid_order()
        for status, words in blocked.items():
            self.assertEqual(self.move(oid, status).status_code, 200)
            r = self.edit(oid, special_instructions="late change")
            self.assertEqual(r.status_code, 409, status)
            self.assertIn(words, r.get_json()["error"])
            actions = self.order(oid)["actions"]
            self.assertFalse(actions["can_edit"])
            self.assertIn(words, actions["edit_reason"])                 # the screen can explain why the button is missing
        cancelled = self.paid_order()
        self.cancel(cancelled)
        r = self.edit(cancelled, special_instructions="x")
        self.assertEqual(r.status_code, 409)
        self.assertIn("cancelled", r.get_json()["error"])

    def test_actions_flag_when_edit_is_allowed(self):
        oid = self.paid_order()
        actions = self.order(oid)["actions"]
        self.assertTrue(actions["can_edit"] and actions["can_cancel"])
        self.assertIsNone(actions["edit_reason"])

    def test_only_the_owner_can_edit(self):
        oid = self.paid_order()
        self.assertEqual(self.edit(oid, who="aina", special_instructions="x").status_code, 404)     # cannot even see it
        r = self.edit(oid, who="manager", special_instructions="x")                                 # staff can see it but not edit
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.edit(oid, who="staff", special_instructions="x").status_code, 403)    # kitchen accounts
        self.assertEqual(self.call("put", f"/orders/{oid}", json={"special_instructions": "x"}).status_code, 401)

    def test_group_orders_cannot_be_edited_by_the_customer(self):
        r = self.call("post", "/groups", "cust", json={"name": "Crew", "split_mode": "itemized",
                                                         "slot_id": self.slot()["id"]})
        code = r.get_json()["group"]["code"]
        self.call("post", f"/groups/{code}/items", "cust", json=self.line("Teh Tarik"))
        group = self.call("post", f"/groups/{code}/lock", "cust").get_json()["group"]
        self.call("post", f"/groups/{code}/pay", "cust", json={"method": "ewallet"})
        oid = group["order"]["id"]
        self.assertEqual(self.order(oid)["status"], "placed")
        r = self.edit(oid, special_instructions="x")
        self.assertEqual(r.status_code, 409)
        self.assertIn("restaurant staff", r.get_json()["error"])
        self.assertFalse(self.order(oid)["actions"]["can_edit"])

    def test_edit_validation_errors(self):
        oid = self.paid_order()
        too_soon = next(s for s in self.call("get", f"/slots?date={TODAY}").get_json()["slots"] if not s["available"])
        cases = [
            ({}, 400, "change the time slot"),
            ({"order_type": "drive_thru"}, 400, "pickup or dine_in"),
            ({"special_instructions": "x" * 301}, 400, "at most 300"),
            ({"special_instructions": ["a"]}, 400, "must be text"),
            ({"slot_id": "abc"}, 400, "whole number"),
            ({"slot_id": None}, 400, "whole number"),
            ({"slot_id": 999999}, 404, "does not exist"),
            ({"slot_id": too_soon["id"]}, 409, "no longer available"),
            ({"order_type": "pickup"}, 400, "not changed anything"),        # same value as now
        ]
        for body, status, words in cases:
            r = self.edit(oid, **body)
            self.assertEqual(r.status_code, status, body)
            self.assertIn(words, r.get_json()["error"], body)
        self.assertEqual(self.order(oid)["modifications"], [])              # nothing was saved by the failed attempts

    def test_html_is_stripped_from_instructions(self):
        oid = self.paid_order()
        self.edit(oid, special_instructions="<b>No</b> onion<script>x</script>")
        self.assertNotIn("<", self.order(oid)["special_instructions"])

    def test_removing_the_instructions_is_allowed(self):
        oid = self.paid_order()
        self.edit(oid, special_instructions="Cut in half")
        self.assertEqual(self.edit(oid, special_instructions="").status_code, 200)
        self.assertIsNone(self.order(oid)["special_instructions"])

    def test_kitchen_screen_shows_the_edited_badge(self):
        oid = self.paid_order()
        other = self.paid_order("aina")
        self.edit(oid, special_instructions="Less sweet")
        tickets = {t["id"]: t for t in self.call("get", "/staff/orders", "staff").get_json()["orders"]}
        self.assertTrue(tickets[oid]["edited"])
        self.assertEqual(tickets[oid]["edited_fields"], ["Special instructions"])
        self.assertFalse(tickets[other]["edited"])
        self.assertEqual(tickets[oid]["special_instructions"], "Less sweet")     # the kitchen sees the new text


# ============================================================================ dine-in table capacity
class TestDineInCapacity(PreOrderBase):
    def test_default_capacity_is_four_tables_per_slot(self):
        self.assertEqual(self.call("get", "/admin/settings", "manager").get_json()["settings"]["dine_in_capacity"], 4)
        slot = self.slot()
        for who in ("cust", "cust", "aina", "daniel"):
            self.assertEqual(self.dine_in(who, slot).status_code, 201)
        r = self.dine_in("cust", slot)                                       # fifth table
        self.assertEqual(r.status_code, 409)
        self.assertIn("No tables are free", r.get_json()["error"])
        self.assertEqual(self.dine_in("cust", self.slot(index=1)).status_code, 201)       # another slot is free
        pickup = self.place(slot=slot)                                      # pickup is never limited
        self.assertEqual(pickup.status_code, 201)

    def test_cancelled_orders_free_their_table(self):
        self.set_setting(dine_in_capacity=1)
        slot = self.slot()
        first = self.dine_in("cust", slot).get_json()["order"]["id"]
        self.assertEqual(self.dine_in("aina", slot).status_code, 409)
        self.cancel(first)
        self.assertEqual(self.dine_in("aina", slot).status_code, 201)

    def test_pickup_to_dine_in_checks_the_tables(self):
        self.set_setting(dine_in_capacity=1)
        slot = self.slot()
        self.assertEqual(self.dine_in("aina", slot).status_code, 201)         # takes the only table in this slot
        oid = self.paid_order(slot=slot)                                     # a pickup order in the same slot
        r = self.edit(oid, order_type="dine_in")
        self.assertEqual(r.status_code, 409)
        self.assertIn("No tables are free", r.get_json()["error"])
        self.assertEqual(self.order(oid)["order_type"], "pickup")           # unchanged after the refusal
        # moving to a slot with a free table at the same time works
        r = self.edit(oid, order_type="dine_in", slot_id=self.slot(index=4)["id"])
        self.assertEqual(r.status_code, 200)

    def test_moving_a_dine_in_order_checks_the_new_slot(self):
        self.set_setting(dine_in_capacity=1)
        busy, free = self.slot(index=1), self.slot(index=2)
        self.dine_in("aina", busy)
        mine = self.dine_in("cust", free).get_json()["order"]["id"]
        self.pay(mine)
        r = self.edit(mine, slot_id=busy["id"])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.edit(mine, slot_id=self.slot(index=3)["id"]).status_code, 200)

    def test_an_order_does_not_block_itself(self):
        self.set_setting(dine_in_capacity=1)
        slot = self.slot()
        mine = self.dine_in("cust", slot).get_json()["order"]["id"]
        self.pay(mine)
        self.assertEqual(self.edit(mine, special_instructions="Quiet table").status_code, 200)

    def test_capacity_setting_is_validated_and_manager_only(self):
        self.assertEqual(self.call("put", "/admin/settings", "manager", json={"dine_in_capacity": 0}).status_code, 400)
        self.assertEqual(self.call("put", "/admin/settings", "manager", json={"dine_in_capacity": "x"}).status_code, 400)
        self.assertEqual(self.call("put", "/admin/settings", "cust", json={"dine_in_capacity": 6}).status_code, 403)
        self.set_setting(dine_in_capacity=6)
        self.assertEqual(self.call("get", "/admin/settings", "manager").get_json()["settings"]["dine_in_capacity"], 6)


# ============================================================================ cancel + refund
class TestCancelAndRefund(PreOrderBase):
    def test_cancel_unpaid_order_has_no_refund_and_is_kept(self):
        tea = self.item("Teh Tarik")["left"]
        oid = self.place().get_json()["order"]["id"]
        r = self.cancel(oid)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertIn("Order Cancelled \u2013 Your order has been successfully cancelled.", body["message"])
        self.assertNotIn("refund is being processed", body["message"])      # nothing was paid, so no refund promise
        self.assertIsNone(body["refund_message"])
        order = self.order(oid)
        self.assertEqual((order["status"], order["refunds"], order["cancellation"]["cancelled_by"]), ("cancelled", [], "customer"))
        self.assertEqual(self.item("Teh Tarik")["left"], tea)               # stock came back

    def test_cancel_paid_order_refunds_with_exact_messages(self):
        oid = self.paid_order()
        before = self.order(oid)
        r = self.cancel(oid, reason="Plans changed")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["message"], CANCEL_OK)
        self.assertEqual(body["refund_message"], REFUND_OK)
        order = body["order"]
        self.assertEqual(order["status"], "cancelled")
        refund = order["refunds"][0]
        self.assertEqual((refund["status"], refund["amount"], refund["cancelled_by"], refund["reason"]),
                         ("success", before["total"], "customer", "Plans changed"))
        self.assertTrue(refund["txn_ref"].startswith("RFD"))
        self.assertEqual(order["refunded_total"], before["total"])
        self.assertEqual(order["cancellation"]["reason"], "Plans changed")

    def test_original_payment_record_is_not_changed_by_a_refund(self):
        oid = self.paid_order()
        before = self.order(oid)["payments"][0]
        self.cancel(oid)
        after = self.order(oid)["payments"][0]
        self.assertEqual(before, after)                                     # still 'success', same amount and reference
        self.assertEqual(after["status"], "success")

    def test_slot_and_stock_are_released(self):
        oid = self.paid_order()
        slot = self.order(oid)["slot"]
        booked = lambda: next(s for s in self.call("get", f"/slots?date={TOMORROW}").get_json()["slots"]
                              if s["id"] == slot["id"])["booked"]
        self.assertEqual(booked(), 1)
        self.cancel(oid)
        self.assertEqual(booked(), 0)

    def test_cancel_notifies_the_customer_about_cancellation_and_refund(self):
        oid = self.paid_order()
        self.cancel(oid)
        msgs = [n["message"] for n in self.call("get", "/notifications", "cust").get_json()["notifications"]]
        self.assertTrue(any("was cancelled. Your refund is being processed." in m for m in msgs))
        self.assertIn(REFUND_OK, msgs)

    def test_cancel_not_allowed_once_the_kitchen_started(self):
        oid = self.paid_order()
        for status, words in (("preparing", "started preparing"), ("ready", "already ready"), ("completed", "completed")):
            self.move(oid, status)
            r = self.cancel(oid)
            self.assertEqual(r.status_code, 409, status)
            self.assertIn(words, r.get_json()["error"])
            self.assertFalse(self.order(oid)["actions"]["can_cancel"])
            self.assertIn(words, self.order(oid)["actions"]["cancel_reason"])
        self.assertEqual(self.order(oid)["refunds"], [])                    # nothing was refunded

    def test_cannot_cancel_twice_or_refund_twice(self):
        oid = self.paid_order()
        self.assertEqual(self.cancel(oid).status_code, 200)
        r = self.cancel(oid)
        self.assertEqual(r.status_code, 409)
        self.assertIn("already cancelled", r.get_json()["error"])
        self.assertEqual(len(self.order(oid)["refunds"]), 1)

    def test_refund_service_never_refunds_a_payment_twice(self):
        oid = self.paid_order()
        with create_app().test_request_context():
            order = db.query_one("SELECT * FROM orders WHERE id=%s", (oid,))
            first = refunds.refund_order(order, "system", "test")
            second = refunds.refund_order(order, "system", "test")
            count = db.query_one("SELECT COUNT(*) AS n FROM refunds WHERE order_id=%s", (oid,))["n"]
            db.finish_request(commit=False)
        self.assertEqual((len(first), len(second), count), (1, 0, 1))

    def test_database_rejects_a_second_refund_row_for_the_same_payment(self):
        oid = self.paid_order()
        self.cancel(oid)
        with create_app().test_request_context():
            pay = db.query_one("SELECT id, amount FROM payments WHERE order_id=%s", (oid,))
            with self.assertRaises(Exception):                              # UNIQUE (payment_id)
                db.execute("INSERT INTO refunds (payment_id, order_id, amount, status, cancelled_by, txn_ref, created_at)"
                           " VALUES (%s,%s,%s,'success','customer','DUPLICATE1',%s)", (pay["id"], oid, pay["amount"], "2026-01-01"))
            db.finish_request(commit=False)

    def test_only_the_owner_can_cancel(self):
        oid = self.paid_order()
        self.assertEqual(self.cancel(oid, who="aina").status_code, 404)
        self.assertEqual(self.cancel(oid, who="manager").status_code, 403)
        self.assertEqual(self.cancel(oid, who="staff").status_code, 403)
        self.assertEqual(self.call("post", f"/orders/{oid}/cancel").status_code, 401)
        self.assertEqual(self.order(oid)["status"], "placed")

    def test_reason_validation(self):
        oid = self.paid_order()
        r = self.cancel(oid, reason="x" * 201)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.order(oid)["status"], "placed")
        self.assertEqual(self.cancel(oid, reason=["bad"]).status_code, 400)
        self.assertEqual(self.cancel(oid, reason="<b>Changed</b> my mind").status_code, 200)
        self.assertEqual(self.order(oid)["cancellation"]["reason"], "Changed my mind")

    def test_cancel_works_without_a_request_body(self):
        oid = self.place().get_json()["order"]["id"]
        self.assertEqual(self.call("post", f"/orders/{oid}/cancel", "cust").status_code, 200)

    def test_cancelled_orders_are_excluded_from_sales_reports(self):
        oid = self.paid_order()
        report = lambda: self.call("get", f"/admin/reports/sales?period=daily&date={TODAY}", "manager").get_json()["report"]
        self.assertEqual((report()["order_count"], report()["gross_sales"]), (1, 7.8))      # counted while it is paid
        self.cancel(oid)
        self.assertEqual((report()["order_count"], report()["gross_sales"]), (0, 0))        # refunded, so not counted

    def test_group_order_cannot_be_cancelled_by_the_customer_but_kitchen_refunds_everyone(self):
        r = self.call("post", "/groups", "cust", json={"name": "Crew", "split_mode": "itemized",
                                                         "slot_id": self.slot()["id"]})
        code = r.get_json()["group"]["code"]
        self.call("post", f"/groups/{code}/join", "aina")
        self.call("post", f"/groups/{code}/items", "cust", json=self.line("Teh Tarik"))
        self.call("post", f"/groups/{code}/items", "aina", json=self.line("Mineral Water"))
        oid = self.call("post", f"/groups/{code}/lock", "cust").get_json()["group"]["order"]["id"]
        self.call("post", f"/groups/{code}/pay", "cust", json={"method": "ewallet"})
        self.call("post", f"/groups/{code}/pay", "aina", json={"method": "card"})
        r = self.cancel(oid)
        self.assertEqual(r.status_code, 409)                                 # staff handle paid group orders
        r = self.move(oid, "cancelled", reason="Kitchen flooded")
        self.assertEqual(r.status_code, 200)
        order = self.order(oid)
        self.assertEqual(sorted(x["status"] for x in order["refunds"]), ["success", "success"])
        self.assertEqual(len({x["payer_id"] for x in order["refunds"]}), 2)  # each member gets their own refund
        aina = [n["message"] for n in self.call("get", "/notifications", "aina").get_json()["notifications"]]
        self.assertIn(REFUND_OK, aina)


# ============================================================================ kitchen / system cancellation
class TestCancellationReasons(PreOrderBase):
    def test_kitchen_must_give_a_reason(self):
        oid = self.paid_order()
        for body in ({}, {"reason": ""}, {"reason": "   "}, {"reason": "ab"}, {"reason": "x" * 201}):
            r = self.move(oid, "cancelled", **body)
            self.assertEqual(r.status_code, 400, body)
        self.assertEqual(self.order(oid)["status"], "placed")               # still not cancelled

    def test_kitchen_cancellation_is_recorded_and_refunded_with_its_own_message(self):
        oid = self.paid_order()
        self.move(oid, "preparing")
        r = self.move(oid, "cancelled", reason="Out of chicken")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("refunded", r.get_json()["message"])
        order = self.order(oid)
        self.assertEqual((order["cancellation"]["cancelled_by"], order["cancellation"]["reason"]),
                         ("kitchen", "Out of chicken"))
        self.assertEqual((order["refunds"][0]["cancelled_by"], order["refunds"][0]["status"]), ("kitchen", "success"))
        msgs = [n["message"] for n in self.call("get", "/notifications", "cust").get_json()["notifications"]]
        kitchen_text = [m for m in msgs if "cancelled by the kitchen" in m]
        self.assertTrue(kitchen_text and "Out of chicken" in kitchen_text[0])
        self.assertIn(REFUND_OK, msgs)

    def test_customer_and_kitchen_notifications_are_different(self):
        mine = self.paid_order()
        self.cancel(mine)
        theirs = self.paid_order()
        self.move(theirs, "cancelled", reason="Gas problem")
        msgs = [n["message"] for n in self.call("get", "/notifications", "cust").get_json()["notifications"]]
        self.assertTrue(any("was cancelled. Your refund" in m and "kitchen" not in m for m in msgs))
        self.assertTrue(any("cancelled by the kitchen" in m for m in msgs))

    def test_unpaid_expiry_is_cancelled_by_system(self):
        oid = self.place().get_json()["order"]["id"]
        with at(12, 11):
            order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual((order["status"], order["cancellation"]["cancelled_by"], order["refunds"]), ("cancelled", "system", []))
        self.assertEqual(order["cancellation"]["cancelled_by_label"], "System (payment time ran out)")

    def test_only_kitchen_staff_can_use_the_status_endpoint(self):
        oid = self.paid_order()
        r = self.call("put", f"/staff/orders/{oid}/status", "cust", json={"status": "cancelled", "reason": "no"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.order(oid)["status"], "placed")

    def test_kitchen_cannot_cancel_a_finished_order(self):
        oid = self.paid_order()
        for s in ("preparing", "ready", "completed"):
            self.move(oid, s)
        self.assertEqual(self.move(oid, "cancelled", reason="Too late").status_code, 409)
        self.assertEqual(self.order(oid)["status"], "completed")

    def test_deleting_an_account_cancels_its_unpaid_orders_but_keeps_them(self):
        oid = self.place().get_json()["order"]["id"]
        r = self.call("delete", "/auth/me", "cust", json={"password": "Customer@123"})
        self.assertEqual(r.status_code, 200)
        order = self.call("get", f"/orders/{oid}", "manager").get_json()["order"]
        self.assertEqual(order["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
