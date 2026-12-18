"""Module 6 Sales Analytics: saved sales reports. Manager only.
POST creates, GET lists/opens, PUT edits and regenerates, DELETE removes, /export keeps the CSV and PDF downloads."""
from flask import Blueprint, Response, g, jsonify, request

from security import ApiError, json_body, login_required
from services import reports, saved_reports

bp = Blueprint("saved_reports", __name__)


@bp.get("/admin/reports/saved")
@login_required("manager")
def list_saved():
    a = request.args
    rows = saved_reports.search(a.get("q"), a.get("type"), a.get("from"), a.get("to"))
    return jsonify({"reports": rows})


@bp.post("/admin/reports/saved")
@login_required("manager")
def create_saved():
    row = saved_reports.create(json_body(), g.user["id"])
    return jsonify({"message": "Sales report saved successfully.", "report": row}), 201


@bp.get("/admin/reports/saved/<int:report_id>")
@login_required("manager")
def open_saved(report_id):
    return jsonify(saved_reports.open_report(report_id))


@bp.put("/admin/reports/saved/<int:report_id>")
@login_required("manager")
def update_saved(report_id):
    row = saved_reports.update(report_id, json_body())
    return jsonify({"message": "Sales report updated and regenerated successfully.", "report": row})


@bp.delete("/admin/reports/saved/<int:report_id>")
@login_required("manager")
def delete_saved(report_id):
    row = saved_reports.delete(report_id)
    return jsonify({"message": f"Sales report '{row['title']}' deleted successfully."})


@bp.get("/admin/reports/saved/<int:report_id>/export")
@login_required("manager")
def export_saved(report_id):
    """Same CSV / PDF export as the live report, for a saved report's date range."""
    built = saved_reports.open_report(report_id)
    fmt = request.args.get("format", "csv")
    if fmt == "csv":
        body, mime = reports.to_csv(built["report"]), "text/csv; charset=utf-8"
    elif fmt == "pdf":
        body, mime = reports.to_pdf(built["report"]), "application/pdf"
    else:
        raise ApiError("Format must be csv or pdf.")
    name = f"report-{report_id}-{built['saved']['start_date']}"
    return Response(body, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})
