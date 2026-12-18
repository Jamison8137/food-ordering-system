"""Restaurant settings (opening hours, slot size ...) stored in the `settings` table."""
import timeutil
from db import execute, execute_count, query_all
from security import ApiError, check_hhmm, clean_text, to_int

DEFAULTS = {
    "restaurant_name": "Sedap Corner",
    "open_time": "10:00",
    "close_time": "22:00",
    "slot_minutes": "15",           # length of one pickup / dine-in window
    "avg_prep_minutes": "8",        # average preparation time per order
    "kitchen_stations": "2",        # orders cooked in parallel
    "slot_capacity": "6",           # max orders one time slot takes; then it shows "Full"
    "lead_minutes": "10",           # a slot must start at least this far in the future
    "payment_hold_minutes": "10",   # unpaid orders release stock + slot after this long
    "dine_in_capacity": "4",        # tables (= dine-in orders) that one time slot can seat
}
INT_KEYS = ("slot_minutes", "slot_capacity", "avg_prep_minutes", "kitchen_stations",
            "lead_minutes", "payment_hold_minutes", "dine_in_capacity")


def get_settings():
    values = dict(DEFAULTS)
    for row in query_all("SELECT skey, svalue FROM settings"):
        if row["skey"] in values:
            values[row["skey"]] = row["svalue"]
    for key in INT_KEYS:
        values[key] = int(values[key])
    return values


def _save(key, value):
    changed = execute_count("UPDATE settings SET svalue=%s WHERE skey=%s", (str(value), key))
    if not changed:
        execute("INSERT INTO settings (skey, svalue) VALUES (%s, %s)", (key, str(value)))


def update_settings(data):
    current = get_settings()
    new = dict(current)
    if "restaurant_name" in data:
        new["restaurant_name"] = clean_text(data["restaurant_name"], 60, True, "Restaurant name")
    for key in ("open_time", "close_time"):
        if key in data:
            new[key] = check_hhmm(data[key], key.replace("_", " ").title())
    limits = {"slot_minutes": (5, 120), "slot_capacity": (1, 100), "avg_prep_minutes": (1, 120),
              "kitchen_stations": (1, 20), "lead_minutes": (0, 120), "payment_hold_minutes": (3, 60),
              "dine_in_capacity": (1, 50)}
    for key, (lo, hi) in limits.items():
        if key in data:
            new[key] = to_int(data[key], key.replace("_", " ").title(), lo, hi)
    if new["open_time"] >= new["close_time"]:
        raise ApiError("Opening time must be earlier than closing time.")
    for key in DEFAULTS:
        if new[key] != current[key]:
            _save(key, new[key])

    # Future slots that nobody has booked are rebuilt from the new settings.
    if any(new[k] != current[k] for k in ("open_time", "close_time", "slot_minutes")):
        today = timeutil.today()
        execute(
            "DELETE FROM time_slots WHERE slot_date >= %s AND id NOT IN "
            "(SELECT slot_id FROM orders WHERE slot_id IS NOT NULL) AND id NOT IN "
            "(SELECT slot_id FROM group_orders WHERE slot_id IS NOT NULL)", (today,))
    return new
