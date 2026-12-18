"""Module 6 Sales Analytics: saved sales reports (Create / View / Update / Delete).

A saved report stores only its headline numbers (total sales, order count, top item, peak hour) as in the ERD.
The full tables and charts are recalculated from the orders each time the report is opened or exported,
so the page can tell the manager when the saved numbers are out of date."""
import timeutil
from db import execute, query_all, query_one
from security import ApiError, check_date, clean_text
from services import reports

TYPES = ("daily", "weekly", "monthly")
MAX_DAYS = {"daily": 1, "weekly": 7, "monthly": 31}          # longest date range each report type may cover


def _row(r):
    return {"id": r["id"], "title": r["title"], "report_type": r["report_type"],
            "start_date": r["start_date"].isoformat(), "end_date": r["end_date"].isoformat(),
            "total_sales": float(r["total_sales"]), "total_orders": r["total_orders"],
            "top_item": r["top_item"], "peak_hour": r["peak_hour"],
            "created_by": r.get("created_by_name"), "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _validate(data, report_id=None):
    """Checks from the flowchart: required fields, valid date range, unique title, then 'any sales data found?'.
    Returns (title, type, start, end, freshly built report)."""
    title = clean_text(data.get("title"), 100, True, "Report title")
    report_type = data.get("report_type")
    if report_type not in TYPES:
        raise ApiError("Report type must be daily, weekly or monthly.")
    if not data.get("start_date") or not data.get("end_date"):
        raise ApiError("Start date and end date are required.")
    start, end = check_date(data["start_date"], "Start date"), check_date(data["end_date"], "End date")
    if start > end:
        raise ApiError("The start date must not be after the end date.")
    if end > timeutil.today():
        raise ApiError("The date range cannot be in the future.")
    if (end - start).days + 1 > MAX_DAYS[report_type]:
        raise ApiError(f"A {report_type} report can cover at most {MAX_DAYS[report_type]} day(s).")
    clash = query_one("SELECT id FROM sales_reports WHERE LOWER(title)=LOWER(%s)", (title,))
    if clash and clash["id"] != report_id:
        raise ApiError("A saved report with this title already exists. Please use a different title.", 409)
    built = reports.report_for_range(report_type, start, end)
    if built["order_count"] == 0:
        raise ApiError("No sales data found for that date range, so the report was not saved.")
    return title, report_type, start, end, built


def _summary(built):
    top = built["top_items"][0]["name"] if built["top_items"] else None
    return built["gross_sales"], built["order_count"], top, built["peak_hour"]


def create(data, user_id):
    title, rtype, start, end, built = _validate(data)
    sales, count, top, peak = _summary(built)
    now = timeutil.now()
    rid = execute("INSERT INTO sales_reports (user_id, title, report_type, start_date, end_date, total_sales, "
                  "total_orders, top_item, peak_hour, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (user_id, title, rtype, start, end, sales, count, top, peak, now, now))
    return get(rid)


def update(report_id, data):
    get(report_id)                                                   # 404 when it does not exist
    title, rtype, start, end, built = _validate(data, report_id)
    sales, count, top, peak = _summary(built)                         # regenerate with the new settings
    execute("UPDATE sales_reports SET title=%s, report_type=%s, start_date=%s, end_date=%s, total_sales=%s, "
            "total_orders=%s, top_item=%s, peak_hour=%s, updated_at=%s WHERE id=%s",
            (title, rtype, start, end, sales, count, top, peak, timeutil.now(), report_id))
    return get(report_id)


def get(report_id):
    r = query_one("SELECT s.*, u.name AS created_by_name FROM sales_reports s JOIN users u ON u.id = s.user_id "
                  "WHERE s.id=%s", (report_id,))
    if not r:
        raise ApiError("Saved report not found.", 404)
    return _row(r)


def search(keyword, report_type, date_from, date_to):
    """Saved reports filtered by title keyword (max 50 chars), type and a date window the report must sit inside."""
    where, args = [], []
    keyword = clean_text(keyword, 51, field="Keyword")
    if len(keyword) > 50:
        raise ApiError("Keyword must be at most 50 characters.")
    if keyword:
        where.append("s.title LIKE %s")
        args.append(f"%{keyword}%")
    if report_type:
        if report_type not in TYPES:
            raise ApiError("Report type must be daily, weekly or monthly.")
        where.append("s.report_type = %s")
        args.append(report_type)
    if date_from:
        where.append("s.start_date >= %s")
        args.append(check_date(date_from, "From date"))
    if date_to:
        where.append("s.end_date <= %s")
        args.append(check_date(date_to, "To date"))
    sql = ("SELECT s.*, u.name AS created_by_name FROM sales_reports s JOIN users u ON u.id = s.user_id"
           + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY s.id DESC")
    return [_row(r) for r in query_all(sql, args)]


def open_report(report_id):
    """The saved row plus the full report recalculated now. `changed` is true when today's figures no longer
    match what was saved (for example an order was refunded afterwards)."""
    saved = get(report_id)
    built = reports.report_for_range(saved["report_type"], check_date(saved["start_date"]), check_date(saved["end_date"]))
    changed = (built["gross_sales"], built["order_count"]) != (saved["total_sales"], saved["total_orders"])
    return {"saved": saved, "report": built, "changed": changed}


def delete(report_id):
    saved = get(report_id)
    execute("DELETE FROM sales_reports WHERE id=%s", (report_id,))
    return saved
