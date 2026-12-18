"""Module 2 Inventory Tracking: inventory items. Manager only. Business rules are in services/inventory.py."""
from flask import Blueprint, jsonify, request

from db import query_all
from security import json_body, login_required
from services import inventory

bp = Blueprint("inventory", __name__)


@bp.get("/admin/inventory")
@login_required("manager")
def list_inventory():
    a = request.args
    return jsonify({"items": inventory.list_items(a.get("q"), a.get("category"), a.get("alert")),
                    "summary": {k: v for k, v in inventory.summary().items() if k != "attention"},
                    "units": list(inventory.UNITS),
                    "menu_items": [{"id": m["id"], "name": m["name"]} for m in query_all(
                        "SELECT id, name FROM menu_items WHERE is_deleted=0 ORDER BY name")]})


@bp.get("/admin/inventory/<int:item_id>")
@login_required("manager")
def get_inventory(item_id):
    return jsonify({"item": inventory.get(item_id)})


@bp.post("/admin/inventory")
@login_required("manager")
def create_inventory():
    return jsonify({"message": "Inventory item added successfully.", "item": inventory.create(json_body())}), 201


@bp.put("/admin/inventory/<int:item_id>")
@login_required("manager")
def update_inventory(item_id):
    return jsonify({"message": "Inventory item updated successfully.", "item": inventory.update(item_id, json_body())})


@bp.delete("/admin/inventory/<int:item_id>")
@login_required("manager")
def delete_inventory(item_id):
    item = inventory.delete(item_id)
    return jsonify({"message": f"Inventory item '{item['name']}' deleted successfully."})
