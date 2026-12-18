"""Sales Analytics & Report Generation: daily / weekly / monthly reports with CSV and PDF export.
Only paid orders (placed, preparing, ready, completed) count towards sales."""
import csv
import io
from datetime import datetime, timedelta

import timeutil
from db import in_clause, query_all
from security import ApiError
from services import pricing
from services.orders import PAID_STATES
from services.settings import get_settings


def period_range(period, day):
    if period == "daily":
        return day, day
    if period == "weekly":                                   # Monday - Sunday
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    if period == "monthly":
        start = day.replace(day=1)
        nxt = (start + timedelta(days=32)).replace(day=1)
        return start, nxt - timedelta(days=1)
    raise ApiError("Period must be daily, weekly or monthly.")


def _paid_orders(start, end):
    lo = datetime.combine(start, datetime.min.time())
    hi = datetime.combine(end + timedelta(days=1), datetime.min.time())
    return query_all(
        f"SELECT * FROM orders WHERE status IN ({in_clause(len(PAID_STATES))}) "
        f"AND created_at >= %s AND created_at < %s ORDER BY created_at", [*PAID_STATES, lo, hi])


def _order_items(order_ids):
    rows = []
    for i in range(0, len(order_ids), 500):
        chunk = order_ids[i:i + 500]
        rows += query_all(f"SELECT order_id, item_name, quantity, line_total FROM order_items "
                          f"WHERE order_id IN ({in_clause(len(chunk))})", chunk)
    return rows


def _payment_methods(order_ids):
    methods = {}
    for i in range(0, len(order_ids), 500):
        chunk = order_ids[i:i + 500]
        for r in query_all(f"SELECT order_id, method FROM payments WHERE status IN ('success','refunded') AND "
                           f"order_id IN ({in_clause(len(chunk))})", chunk):
            methods.setdefault(r["order_id"], set()).add(r["method"])
    return methods


def sales_report(period, day):
    start, end = period_range(period, day)
    return report_for_range(period, start, end)


def report_for_range(period, start, end):
    """Build the full report for any start..end dates (used by the live report and by saved reports)."""
    orders = _paid_orders(start, end)
    ids = [o["id"] for o in orders]
    gross = sum((pricing.D(o["total"]) for o in orders), pricing.D(0))
    discounts = sum((pricing.D(o["discount_total"]) for o in orders), pricing.D(0))

    top = {}
    for it in _order_items(ids):
        row = top.setdefault(it["item_name"], {"name": it["item_name"], "quantity": 0, "revenue": pricing.D(0)})
        row["quantity"] += it["quantity"]
        row["revenue"] += pricing.D(it["line_total"])
    top_items = sorted(top.values(), key=lambda r: (-r["quantity"], -r["revenue"]))[:10]
    top_items = [{"name": r["name"], "quantity": r["quantity"], "revenue": float(pricing.money(r["revenue"]))}
                 for r in top_items]

    hours = {}
    for o in orders:
        h = o["created_at"].hour
        row = hours.setdefault(h, {"hour": f"{h:02d}:00", "orders": 0, "sales": pricing.D(0)})
        row["orders"] += 1
        row["sales"] += pricing.D(o["total"])
    by_hour = [{"hour": r["hour"], "orders": r["orders"], "sales": float(pricing.money(r["sales"]))}
               for _, r in sorted(hours.items())]
    peak = max(by_hour, key=lambda r: (r["orders"], r["sales"]))["hour"] if by_hour else None

    days = {}
    d = start
    while d <= end:
        days[d] = {"date": d.isoformat(), "orders": 0, "sales": pricing.D(0)}
        d += timedelta(days=1)
    for o in orders:
        row = days[o["created_at"].date()]
        row["orders"] += 1
        row["sales"] += pricing.D(o["total"])
    trend = [{"date": r["date"], "orders": r["orders"], "sales": float(pricing.money(r["sales"]))}
             for r in days.values()]

    methods = _payment_methods(ids)
    transactions = [{
        "order_no": o["order_no"], "time": o["created_at"].strftime("%Y-%m-%d %H:%M"),
        "type": "Dine-in" if o["order_type"] == "dine_in" else "Pickup", "status": o["status"],
        "payment": ", ".join(sorted(methods.get(o["id"], []))) or "-", "total": float(pricing.money(o["total"])),
    } for o in orders]

    return {
        "period": period, "start": start.isoformat(), "end": end.isoformat(),
        "gross_sales": float(pricing.money(gross)), "order_count": len(orders),
        "average_order_value": float(pricing.money(gross / len(orders))) if orders else 0.0,
        "discount_given": float(pricing.money(discounts)),
        "top_items": top_items, "by_hour": by_hour, "peak_hour": peak, "trend": trend,
        "transactions": transactions,
    }


def to_csv(report):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"{get_settings()['restaurant_name']} - {report['period'].title()} sales report"])
    w.writerow(["From", report["start"], "To", report["end"]])
    w.writerow([])
    w.writerow(["Summary"])
    w.writerow(["Gross sales (RM)", f"{report['gross_sales']:.2f}"])
    w.writerow(["Number of orders", report["order_count"]])
    w.writerow(["Average order value (RM)", f"{report['average_order_value']:.2f}"])
    w.writerow(["Discounts given (RM)", f"{report['discount_given']:.2f}"])
    w.writerow(["Peak ordering hour", report["peak_hour"] or "-"])
    w.writerow([])
    w.writerow(["Top selling items"])
    w.writerow(["Item", "Quantity sold", "Revenue (RM)"])
    for r in report["top_items"]:
        w.writerow([r["name"], r["quantity"], f"{r['revenue']:.2f}"])
    w.writerow([])
    w.writerow(["Peak ordering periods"])
    w.writerow(["Hour", "Orders", "Sales (RM)"])
    for r in report["by_hour"]:
        w.writerow([r["hour"], r["orders"], f"{r['sales']:.2f}"])
    w.writerow([])
    w.writerow(["Transactions"])
    w.writerow(["Order no", "Time", "Type", "Status", "Payment", "Total (RM)"])
    for t in report["transactions"]:
        w.writerow([t["order_no"], t["time"], t["type"], t["status"], t["payment"], f"{t['total']:.2f}"])
    return buf.getvalue().encode("utf-8-sig")        # BOM so Excel shows UTF-8 correctly


def to_pdf(report):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f"{report['period'].title()} sales report")

    def table(rows, widths=None):
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#b4442a")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9bfb2")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#faf5ee")]),
            ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ]))
        return t

    story = [Paragraph(f"{get_settings()['restaurant_name']} - {report['period'].title()} Sales Report", styles["Title"]),
             Paragraph(f"Period: {report['start']} to {report['end']}", styles["Normal"]), Spacer(1, 6 * mm)]
    story.append(table([
        ["Summary", "Value"],
        ["Gross sales", f"RM {report['gross_sales']:.2f}"], ["Number of orders", str(report["order_count"])],
        ["Average order value", f"RM {report['average_order_value']:.2f}"],
        ["Discounts given", f"RM {report['discount_given']:.2f}"], ["Peak ordering hour", report["peak_hour"] or "-"],
    ], [80 * mm, 60 * mm]))
    story += [Spacer(1, 6 * mm), Paragraph("Top selling items", styles["Heading3"])]
    top_rows = [[r["name"], r["quantity"], f"{r['revenue']:.2f}"] for r in report["top_items"]] or [["No sales", "", ""]]
    story.append(table([["Item", "Qty", "Revenue (RM)"]] + top_rows, [90 * mm, 25 * mm, 35 * mm]))
    story += [Spacer(1, 6 * mm), Paragraph("Peak ordering periods", styles["Heading3"])]
    story.append(table([["Hour", "Orders", "Sales (RM)"]] +
                       [[r["hour"], r["orders"], f"{r['sales']:.2f}"] for r in report["by_hour"]], [50 * mm, 40 * mm, 40 * mm]))
    story += [Spacer(1, 6 * mm), Paragraph("Transactions", styles["Heading3"])]
    rows = [["Order no", "Time", "Type", "Payment", "Total (RM)"]] + [
        [t["order_no"], t["time"], t["type"], t["payment"], f"{t['total']:.2f}"] for t in report["transactions"][:300]]
    story.append(table(rows, [35 * mm, 38 * mm, 22 * mm, 45 * mm, 25 * mm]))
    if len(report["transactions"]) > 300:
        story.append(Paragraph(f"... {len(report['transactions']) - 300} more transactions (see the CSV export).",
                               styles["Italic"]))
    doc.build(story)
    return out.getvalue()


def last_days_trend(days=7):
    end = timeutil.today()
    start = end - timedelta(days=days - 1)
    orders = _paid_orders(start, end)
    per = {start + timedelta(days=i): {"orders": 0, "sales": pricing.D(0)} for i in range(days)}
    for o in orders:
        per[o["created_at"].date()]["orders"] += 1
        per[o["created_at"].date()]["sales"] += pricing.D(o["total"])
    return [{"date": d.isoformat(), "orders": v["orders"], "sales": float(pricing.money(v["sales"]))}
            for d, v in per.items()]
