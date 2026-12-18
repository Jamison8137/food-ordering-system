"""Module 2 Inventory Tracking: inventory items (add / view / update / delete), warnings and the menu link.
Run:  python -m unittest tests.test_inventory -v"""
import unittest
from datetime import timedelta

from tests.test_api import TODAY, Base, setUpModule  # noqa: F401

URL = "/admin/inventory"


class TestInventory(Base):
    def body(self, **over):
        data = {"name": "Fresh chicken", "category": "Meat", "quantity": 10, "unit": "kg", "reorder_level": 4,
                "received_date": TODAY.isoformat(), "expiry_date": (TODAY + timedelta(days=10)).isoformat(),
                "is_perishable": True, "usage_per_item": 0}
        data.update(over)
        return data

    def add(self, who="manager", **over):
        return self.call("post", URL, who, json=self.body(**over))

    def items(self, qs=""):
        return self.call("get", URL + qs, "manager").get_json()["items"]

    # ---------------------------------------------------------------- add
    def test_add_item(self):
        r = self.add()
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["message"], "Inventory item added successfully.")
        item = r.get_json()["item"]
        self.assertEqual((item["name"], item["quantity"], item["unit"], item["alerts"]), ("Fresh chicken", 10, "kg", []))
        self.assertEqual(len(self.items()), 1)

    def test_add_validation(self):
        past, future = (TODAY - timedelta(days=5)).isoformat(), (TODAY + timedelta(days=5)).isoformat()
        cases = [
            ({"name": ""}, "required"), ({"name": "x" * 101}, "at most 100"), ({"category": ""}, "required"),
            ({"unit": "tonne"}, "Unit must be"), ({"quantity": -1}, "Quantity"), ({"quantity": ""}, "required"),
            ({"quantity": "abc"}, "Quantity"), ({"reorder_level": -2}, "Reorder level"),
            ({"usage_per_item": -1}, "Usage per item"),
            ({"received_date": ""}, "Received date is required"), ({"received_date": "bad"}, "YYYY-MM-DD"),
            ({"received_date": future, "expiry_date": (TODAY + timedelta(days=9)).isoformat()}, "future"),
            ({"expiry_date": past}, "before the received date"),
            ({"expiry_date": "", "is_perishable": True}, "needs an expiry date"),
        ]
        for over, words in cases:
            r = self.add(**over)
            self.assertEqual(r.status_code, 400, over)
            self.assertIn(words, r.get_json()["error"], over)
        self.assertEqual(self.items(), [])

    def test_duplicate_name_rejected_ignoring_case(self):
        self.add()
        r = self.add(name="FRESH CHICKEN")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already exists", r.get_json()["error"])

    def test_non_perishable_may_have_no_expiry(self):
        r = self.add(name="Rice", is_perishable=False, expiry_date="")
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.get_json()["item"]["expiry_date"])

    def test_manager_only(self):
        for who, code in (("staff", 403), ("cust", 403), (None, 401)):
            self.assertEqual(self.add(who).status_code, code)
            self.assertEqual(self.call("get", URL, who).status_code, code)
        iid = self.add().get_json()["item"]["id"]
        for who, code in (("staff", 403), ("cust", 403), (None, 401)):
            self.assertEqual(self.call("put", f"{URL}/{iid}", who, json=self.body()).status_code, code)
            self.assertEqual(self.call("delete", f"{URL}/{iid}", who).status_code, code)

    # ---------------------------------------------------------------- view + warnings
    def test_warnings_for_low_stock_expiring_and_expired(self):
        soon = (TODAY + timedelta(days=2)).isoformat()
        self.add(name="Healthy")
        self.add(name="Low milk", quantity=3, reorder_level=5)
        self.add(name="Empty rice", quantity=0, reorder_level=5, is_perishable=False, expiry_date="")
        self.add(name="Soon fish", expiry_date=soon)
        self.add(name="Old cream", received_date=(TODAY - timedelta(days=9)).isoformat(),
                 expiry_date=(TODAY - timedelta(days=1)).isoformat())
        alerts = {i["name"]: i["alerts"] for i in self.items()}
        self.assertEqual(alerts["Healthy"], [])
        self.assertEqual(alerts["Low milk"], ["low"])
        self.assertEqual(alerts["Empty rice"], ["out"])
        self.assertEqual(alerts["Soon fish"], ["expires_soon"])
        self.assertEqual(alerts["Old cream"], ["expired"])
        names = lambda qs: sorted(i["name"] for i in self.items(qs))
        self.assertEqual(names("?alert=low"), ["Empty rice", "Low milk"])
        self.assertEqual(names("?alert=expiring"), ["Soon fish"])
        self.assertEqual(names("?alert=expired"), ["Old cream"])
        summary = self.call("get", URL, "manager").get_json()["summary"]
        self.assertEqual((summary["low"], summary["expiring"], summary["expired"]), (2, 1, 1))
        self.assertEqual(len(self.call("get", "/admin/dashboard", "manager").get_json()["inventory_alerts"]), 4)

    def test_search_and_filter_validation(self):
        self.add()
        self.add(name="Jasmine rice", category="Dry goods", is_perishable=False, expiry_date="")
        self.assertEqual([i["name"] for i in self.items("?q=rice")], ["Jasmine rice"])
        self.assertEqual([i["name"] for i in self.items("?category=Meat")], ["Fresh chicken"])
        self.assertEqual(self.items("?q=zzz"), [])
        self.assertEqual(self.call("get", URL + "?alert=bad", "manager").status_code, 400)
        self.assertEqual(self.call("get", URL + "?q=" + "a" * 51, "manager").status_code, 400)
        iid = self.items("?q=rice")[0]["id"]
        self.assertEqual(self.call("get", f"{URL}/{iid}", "manager").get_json()["item"]["name"], "Jasmine rice")
        self.assertEqual(self.call("get", f"{URL}/9999", "manager").status_code, 404)

    # ---------------------------------------------------------------- update
    def test_update_item(self):
        iid = self.add().get_json()["item"]["id"]
        r = self.call("put", f"{URL}/{iid}", "manager", json=self.body(quantity=2, reorder_level=5, name="Chicken breast"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["message"], "Inventory item updated successfully.")
        item = r.get_json()["item"]
        self.assertEqual((item["name"], item["quantity"], item["alerts"]), ("Chicken breast", 2, ["low"]))

    def test_update_validation(self):
        a = self.add().get_json()["item"]["id"]
        self.add(name="Other")
        for over, code in (({"name": "other"}, 409), ({"quantity": -5}, 400), ({"unit": "x"}, 400)):
            self.assertEqual(self.call("put", f"{URL}/{a}", "manager", json=self.body(**over)).status_code, code, over)
        self.assertEqual(self.call("put", f"{URL}/9999", "manager", json=self.body()).status_code, 404)
        self.assertEqual(self.call("put", f"{URL}/{a}", "manager", json=self.body()).status_code, 200)   # same name is fine

    # ---------------------------------------------------------------- delete
    def test_delete_item(self):
        iid = self.add().get_json()["item"]["id"]
        r = self.call("delete", f"{URL}/{iid}", "manager")
        self.assertEqual(r.status_code, 200)
        self.assertIn("deleted successfully", r.get_json()["message"])
        self.assertEqual(self.items(), [])
        self.assertEqual(self.call("delete", f"{URL}/{iid}", "manager").status_code, 404)

    def test_delete_is_blocked_while_a_menu_item_uses_it(self):
        tea = self.item("Teh Tarik")["id"]
        iid = self.add(menu_item_ids=[tea]).get_json()["item"]["id"]
        r = self.call("delete", f"{URL}/{iid}", "manager")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Teh Tarik", r.get_json()["error"])
        self.call("put", f"{URL}/{iid}", "manager", json=self.body(menu_item_ids=[]))      # unlink, then it can go
        self.assertEqual(self.call("delete", f"{URL}/{iid}", "manager").status_code, 200)

    # ---------------------------------------------------------------- link with menu + ordering
    def test_link_rules(self):
        tea = self.item("Teh Tarik")["id"]
        self.add(menu_item_ids=[tea])
        r = self.add(name="Milk", menu_item_ids=[tea])
        self.assertEqual(r.status_code, 409)                                  # one menu item, one inventory item
        self.assertEqual(self.add(name="Milk2", menu_item_ids=[99999]).status_code, 404)
        self.assertEqual(self.add(name="Milk3", menu_item_ids="x").status_code, 400)
        self.assertEqual(self.add(name="Milk4", menu_item_ids=[tea, tea]).status_code, 400)
        self.assertEqual(len(self.items()), 1)

    def test_ordering_uses_and_cancelling_returns_the_inventory(self):
        tea = self.item("Teh Tarik")["id"]
        iid = self.add(name="Milk", category="Dairy", unit="litre", quantity=1, usage_per_item=0.25,
                       menu_item_ids=[tea]).get_json()["item"]["id"]
        qty = lambda: self.call("get", f"{URL}/{iid}", "manager").get_json()["item"]["quantity"]
        stock = lambda: self.item("Teh Tarik")["id"] and next(
            i for i in self.call("get", "/admin/menu", "manager").get_json()["items"] if i["id"] == tea)["stock_qty"]
        before_stock = stock()
        oid = self.place().get_json()["order"]["id"]                          # 2 x Teh Tarik
        self.assertEqual(qty(), 0.5)                                         # 2 x 0.25 taken
        self.assertEqual(stock(), before_stock - 2)                          # menu stock still works as before
        self.call("post", f"/orders/{oid}/cancel", "cust")
        self.assertEqual((qty(), stock()), (1, before_stock))                # both put back

    def test_inventory_never_goes_below_zero(self):
        tea = self.item("Teh Tarik")["id"]
        iid = self.add(name="Milk", quantity=0.1, unit="litre", usage_per_item=1, is_perishable=False,
                       expiry_date="", menu_item_ids=[tea]).get_json()["item"]["id"]
        self.assertEqual(self.place().status_code, 201)
        self.assertEqual(self.call("get", f"{URL}/{iid}", "manager").get_json()["item"]["quantity"], 0)


class TestSmallBugFixes(Base):
    def test_admin_menu_form_accepts_bundled_images(self):
        item = next(i for i in self.call("get", "/admin/menu", "manager").get_json()["items"] if i["name"] == "Teh Tarik")
        base = {"name": item["name"], "category_id": item["category_id"], "price": item["price"],
                "description": "Pulled tea"}
        for url, code in (("/images/teh.jpg", 200), ("/uploads/a.png", 200), ("https://x.com/a.png", 200),
                          ("/images/../secret.png", 400), ("ftp://x/a.png", 400), ("javascript:alert(1)", 400)):
            r = self.call("put", f"/admin/menu/{item['id']}", "manager", json={**base, "image_url": url})
            self.assertEqual(r.status_code, code, url)


if __name__ == "__main__":
    unittest.main()
