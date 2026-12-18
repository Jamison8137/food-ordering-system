"""Module 6 Sales Analytics: saved sales reports (create / view / update / delete / export).
Run:  python -m unittest tests.test_reports_saved -v"""
import unittest
from datetime import timedelta

from tests.test_api import TODAY, Base, setUpModule  # noqa: F401


class TestSavedReports(Base):
    URL = "/admin/reports/saved"

    def setUp(self):
        super().setUp()
        self.paid_order()                                   # one paid order today, so a report has data

    def body(self, **over):
        data = {"title": "Today sales", "report_type": "daily", "start_date": TODAY.isoformat(), "end_date": TODAY.isoformat()}
        data.update(over)
        return data

    def create(self, **over):
        return self.call("post", self.URL, "manager", json=self.body(**over))

    # ---------------------------------------------------------------- create
    def test_create_saves_headline_numbers(self):
        r = self.create()
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        rep = r.get_json()["report"]
        self.assertEqual(r.get_json()["message"], "Sales report saved successfully.")
        self.assertEqual((rep["total_sales"], rep["total_orders"], rep["top_item"]), (7.8, 1, "Teh Tarik"))
        self.assertTrue(rep["peak_hour"])

    def test_create_validation(self):
        tomorrow = (TODAY + timedelta(days=1)).isoformat()
        cases = [
            ({"title": ""}, 400, "required"),
            ({"title": "x" * 101}, 400, "at most 100"),
            ({"report_type": "yearly"}, 400, "daily, weekly or monthly"),
            ({"start_date": ""}, 400, "required"),
            ({"start_date": "10/12/2026"}, 400, "YYYY-MM-DD"),
            ({"start_date": tomorrow, "end_date": tomorrow}, 400, "future"),
            ({"end_date": "2026-01-01"}, 400, "after the end date"),
            ({"report_type": "weekly", "start_date": "2026-11-01", "end_date": "2026-11-20"}, 400, "at most 7"),
            ({"report_type": "daily", "start_date": "2026-11-01", "end_date": "2026-11-02"}, 400, "at most 1"),
            ({"start_date": "2020-01-01", "end_date": "2020-01-01"}, 400, "No sales data"),
        ]
        for over, status, words in cases:
            r = self.create(**over)
            self.assertEqual(r.status_code, status, over)
            self.assertIn(words, r.get_json()["error"], over)
        self.assertEqual(self.call("get", self.URL, "manager").get_json()["reports"], [])     # nothing was saved

    def test_title_must_be_unique_ignoring_case(self):
        self.assertEqual(self.create().status_code, 201)
        r = self.create(title="TODAY SALES")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already exists", r.get_json()["error"])

    def test_manager_only(self):
        for who, code in (("cust", 403), ("staff", 403), (None, 401)):
            self.assertEqual(self.call("post", self.URL, who, json=self.body()).status_code, code)
            self.assertEqual(self.call("get", self.URL, who).status_code, code)
        rid = self.create().get_json()["report"]["id"]
        for who, code in (("cust", 403), ("staff", 403), (None, 401)):
            self.assertEqual(self.call("put", f"{self.URL}/{rid}", who, json=self.body()).status_code, code)
            self.assertEqual(self.call("delete", f"{self.URL}/{rid}", who).status_code, code)
            self.assertEqual(self.call("get", f"{self.URL}/{rid}/export", who).status_code, code)

    # ---------------------------------------------------------------- view
    def test_list_search_and_filters(self):
        self.create(title="Alpha daily")
        self.create(title="Beta weekly", report_type="weekly", start_date=(TODAY - timedelta(days=3)).isoformat())
        names = lambda qs: [r["title"] for r in self.call("get", self.URL + qs, "manager").get_json()["reports"]]
        self.assertEqual(sorted(names("")), ["Alpha daily", "Beta weekly"])
        self.assertEqual(names("?q=alph"), ["Alpha daily"])
        self.assertEqual(names("?type=weekly"), ["Beta weekly"])
        self.assertEqual(names(f"?from={TODAY.isoformat()}&to={TODAY.isoformat()}"), ["Alpha daily"])
        self.assertEqual(names("?q=nothing"), [])
        self.assertEqual(self.call("get", self.URL + "?q=" + "a" * 51, "manager").status_code, 400)
        self.assertEqual(self.call("get", self.URL + "?type=yearly", "manager").status_code, 400)
        self.assertEqual(self.call("get", self.URL + "?from=bad", "manager").status_code, 400)

    def test_open_report_flags_changed_figures(self):
        rid = self.create().get_json()["report"]["id"]
        opened = self.call("get", f"{self.URL}/{rid}", "manager").get_json()
        self.assertEqual((opened["changed"], opened["report"]["order_count"]), (False, 1))
        self.paid_order("aina")                                   # a new sale after the report was saved
        opened = self.call("get", f"{self.URL}/{rid}", "manager").get_json()
        self.assertTrue(opened["changed"])
        self.assertEqual(opened["saved"]["total_orders"], 1)      # the saved numbers stay as they were
        self.assertEqual(self.call("get", f"{self.URL}/9999", "manager").status_code, 404)

    # ---------------------------------------------------------------- update
    def test_update_regenerates_and_validates(self):
        rid = self.create().get_json()["report"]["id"]
        self.paid_order("aina")
        r = self.call("put", f"{self.URL}/{rid}", "manager", json=self.body(title="Renamed"))
        self.assertEqual(r.status_code, 200)
        rep = r.get_json()["report"]
        self.assertEqual((rep["title"], rep["total_orders"]), ("Renamed", 2))         # regenerated with the new data
        self.create(title="Other")
        r = self.call("put", f"{self.URL}/{rid}", "manager", json=self.body(title="other"))
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.call("put", f"{self.URL}/{rid}", "manager", json=self.body(report_type="x")).status_code, 400)
        self.assertEqual(self.call("put", f"{self.URL}/{rid}", "manager",
                                   json=self.body(start_date="2020-01-01", end_date="2020-01-01")).status_code, 400)
        self.assertEqual(self.call("put", f"{self.URL}/9999", "manager", json=self.body()).status_code, 404)
        self.assertEqual(self.call("get", f"{self.URL}/{rid}", "manager").get_json()["saved"]["title"], "Renamed")

    def test_keeping_the_same_title_on_update_is_allowed(self):
        rid = self.create().get_json()["report"]["id"]
        self.assertEqual(self.call("put", f"{self.URL}/{rid}", "manager", json=self.body()).status_code, 200)

    # ---------------------------------------------------------------- delete
    def test_delete(self):
        rid = self.create().get_json()["report"]["id"]
        r = self.call("delete", f"{self.URL}/{rid}", "manager")
        self.assertEqual(r.status_code, 200)
        self.assertIn("deleted successfully", r.get_json()["message"])
        self.assertEqual(self.call("get", f"{self.URL}/{rid}", "manager").status_code, 404)
        self.assertEqual(self.call("delete", f"{self.URL}/{rid}", "manager").status_code, 404)

    # ---------------------------------------------------------------- export
    def test_export_csv_and_pdf(self):
        rid = self.create().get_json()["report"]["id"]
        csv = self.call("get", f"{self.URL}/{rid}/export?format=csv", "manager")
        self.assertEqual(csv.status_code, 200)
        self.assertIn("Teh Tarik", csv.get_data(as_text=True))
        pdf = self.call("get", f"{self.URL}/{rid}/export?format=pdf", "manager")
        self.assertEqual((pdf.status_code, pdf.get_data()[:4]), (200, b"%PDF"))
        self.assertEqual(self.call("get", f"{self.URL}/{rid}/export?format=xls", "manager").status_code, 400)

    def test_live_report_and_export_still_work(self):
        r = self.call("get", f"/admin/reports/sales?period=daily&date={TODAY.isoformat()}", "manager")
        self.assertEqual(r.get_json()["report"]["order_count"], 1)
        r = self.call("get", f"/admin/reports/export?period=daily&date={TODAY.isoformat()}&format=csv", "manager")
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()
