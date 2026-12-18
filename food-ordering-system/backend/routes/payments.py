"""Module 4 Digital Payments: payment records screen. Staff and managers can search and view;
only managers can update a status or delete (void) a record. Rules live in services/payment_records.py."""
from flask import Blueprint, g, jsonify, request

from security import ApiError, json_body, login_required, to_int
from services import payment_records

bp = Blueprint("payment_records", __name__)


@bp.get("/payments")
@login_required("staff")
def list_payments():
    a = request.args
    limit = to_int(a.get("limit", 100), "Limit", 1, 200)
    return jsonify({"payments": payment_records.search(a.get("q"), a.get("method"), a.get("status"), limit)})


@bp.get("/payments/<int:payment_id>")
@login_required("staff")
def get_payment(payment_id):
    return jsonify({"payment": payment_records.get(payment_id)})


@bp.put("/payments/<int:payment_id>/status")
@login_required("manager")
def update_payment_status(payment_id):
    result = payment_records.update_status(payment_id, json_body().get("status"), g.user)
    msg = "Payment status updated. The payment is now marked as Success."
    if result["order_released"]:
        msg += " The order is fully paid and has been sent to the kitchen."
    return jsonify({"message": msg, **result})


@bp.delete("/payments/<int:payment_id>")
@login_required("manager")
def delete_payment(payment_id):
    data = request.get_json(silent=True)
    payment_records.void(payment_id, data.get("reason") if isinstance(data, dict) else None, g.user)
    return jsonify({"message": "Payment record deleted. The failed attempt was voided and kept in the audit log."})
