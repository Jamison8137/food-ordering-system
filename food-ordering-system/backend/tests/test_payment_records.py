"""Module 4 Digital Payments: payment records (search / update status / delete = void).
Run:  python -m unittest tests.test_payment_records -v"""
import unittest

from tests.test_api import Base, setUpModule  # noqa: F401


class TestPaymentRecords(Base):
    def failed_payment(self, who="cust", simulate="decline", method="card"):
        """A new unpaid order whose first payment attempt failed. Returns (order id, payment id)."""
        oid = self.place(who).get_json()["order"]["id"]
        self.pay(oid, who, simulate=simulate, method=method)
        pid = self.call("get", f"/orders/{oid}", who).get_json()["order"]["payments"][0]["id"]
        return oid, pid

    def status(self, pid, status, who="manager"):
        return self.call("put", f"/payments/{pid}/status", who, json={"status": status})

    def void(self, pid, who="manager", **body):
        return self.call("delete", f"/payments/{pid}", who, json=body)

    def search(self, qs="", who="manager"):
        return self.call("get", "/payments" + qs, who).get_json()["payments"]

    # ---------------------------------------------------------------- retrieve
    def test_search_by_order_number_method_and_status(self):
        oid = self.paid_order()
        self.failed_payment(method="card")
        order_no = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]["order_no"]
        self.assertEqual(len(self.search()), 2)
        self.assertEqual([p["order_no"] for p in self.search(f"?q={order_no}")], [order_no])
        self.assertEqual([p["method"] for p in self.search("?method=card")], ["card"])
        self.assertEqual([p["status"] for p in self.search("?status=failed")], ["failed"])
        self.assertEqual(self.search("?q=ZZZ-nothing"), [])
        txn = self.search("?status=success")[0]["txn_ref"]
        self.assertEqual(len(self.search(f"?q={txn}")), 1)                 # also searchable by reference

    def test_search_validation_and_roles(self):
        self.assertEqual(self.call("get", "/payments?method=cash", "manager").status_code, 400)
        self.assertEqual(self.call("get", "/payments?status=weird", "manager").status_code, 400)
        self.assertEqual(self.call("get", "/payments?limit=0", "manager").status_code, 400)
        self.assertEqual(self.call("get", "/payments?q=" + "a" * 51, "manager").status_code, 400)
        self.assertEqual(self.call("get", "/payments", "staff").status_code, 200)       # staff may view
        self.assertEqual(self.call("get", "/payments", "cust").status_code, 403)
        self.assertEqual(self.call("get", "/payments").status_code, 401)

    def test_record_details_include_the_refund_separately(self):
        oid = self.paid_order()
        pid = self.search()[0]["id"]
        self.call("post", f"/orders/{oid}/cancel", "cust")
        rec = self.call("get", f"/payments/{pid}", "manager").get_json()["payment"]
        self.assertEqual(rec["status"], "success")                       # original record untouched
        self.assertEqual(rec["refund"]["status"], "success")
        self.assertFalse(rec["can_void"])
        self.assertEqual(self.call("get", "/payments/99999", "manager").status_code, 404)

    # ---------------------------------------------------------------- update
    def test_confirming_a_timed_out_payment_releases_the_order(self):
        oid, pid = self.failed_payment(simulate="timeout")
        r = self.status(pid, "success")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["order_released"])
        self.assertIn("sent to the kitchen", r.get_json()["message"])
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual((order["status"], order["paid_total"]), ("placed", order["total"]))
        self.assertEqual(order["payments"][0]["status"], "success")
        sales = self.call("get", "/admin/reports/sales?period=daily", "manager").get_json()["report"]
        self.assertEqual(sales["order_count"], 1)                         # reports see the order now

    def test_update_only_allows_listed_transitions(self):
        self.paid_order()
        success = self.search("?status=success")[0]
        r = self.status(success["id"], "failed")
        self.assertEqual(r.status_code, 409)
        self.assertIn("cannot be changed", r.get_json()["error"])
        self.assertEqual(self.status(success["id"], "success").status_code, 409)        # no change
        _, pid = self.failed_payment()
        for bad in ("refunded", "voided", "weird", None):
            self.assertEqual(self.status(pid, bad).status_code, 400 if bad in ("refunded", "weird", None) else 409, bad)
        self.assertEqual(self.search("?status=failed")[0]["status"], "failed")           # still failed
        self.assertEqual(self.status(99999, "success").status_code, 404)

    def test_cannot_confirm_when_order_is_no_longer_waiting_or_would_be_overpaid(self):
        oid, pid = self.failed_payment()
        self.call("post", f"/orders/{oid}/cancel", "cust")
        r = self.status(pid, "success")
        self.assertEqual(r.status_code, 409)
        self.assertIn("no longer be confirmed", r.get_json()["error"])
        oid2, pid2 = self.failed_payment()
        self.assertTrue(self.pay(oid2).get_json()["ok"])                  # customer retried and paid
        self.assertEqual(self.status(pid2, "success").status_code, 409)   # order already placed: nothing to confirm

    def test_update_is_manager_only(self):
        _, pid = self.failed_payment()
        for who, code in (("staff", 403), ("cust", 403), (None, 401)):
            self.assertEqual(self.status(pid, "success", who).status_code, code)
        self.assertEqual(self.search("?status=failed")[0]["status"], "failed")

    # ---------------------------------------------------------------- delete (void)
    def test_deleting_a_failed_attempt_voids_it_and_keeps_an_audit_log(self):
        oid, pid = self.failed_payment()
        r = self.void(pid, reason="Duplicate test attempt")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("voided", r.get_json()["message"])
        self.assertEqual(self.search(), [])                                # gone from the normal list
        voided = self.search("?status=voided")
        self.assertEqual(len(voided), 1)
        self.assertEqual((voided[0]["void"]["reason"], voided[0]["void"]["by"]), ("Duplicate test attempt", "Restaurant Manager"))
        order = self.call("get", f"/orders/{oid}", "cust").get_json()["order"]
        self.assertEqual(order["payments"], [])                            # hidden from the customer's receipt
        self.assertEqual(self.void(pid, reason="again").status_code, 409)    # cannot void twice

    def test_successful_payments_can_never_be_deleted(self):
        self.paid_order()
        pid = self.search()[0]["id"]
        r = self.void(pid, reason="Mistake")
        self.assertEqual(r.status_code, 409)
        self.assertIn("financial record", r.get_json()["error"])
        self.assertEqual(self.search()[0]["status"], "success")

    def test_void_validation_and_roles(self):
        _, pid = self.failed_payment()
        for body in ({}, {"reason": ""}, {"reason": "ab"}, {"reason": "x" * 201}):
            self.assertEqual(self.void(pid, **body).status_code, 400, body)
        self.assertEqual(self.call("delete", f"/payments/{pid}", "manager").status_code, 400)      # no body at all
        for who, code in (("staff", 403), ("cust", 403), (None, 401)):
            self.assertEqual(self.void(pid, who, reason="Not allowed").status_code, code)
        self.assertEqual(self.void(99999, reason="Missing one").status_code, 404)
        self.assertEqual(self.search("?status=failed")[0]["id"], pid)       # still there


if __name__ == "__main__":
    unittest.main()
