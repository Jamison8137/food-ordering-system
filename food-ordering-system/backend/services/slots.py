"""Smart Time-Slot & Pickup Booking (Unique Function 1): each time slot takes a limited number of orders
(setting slot_capacity, default 6) and shows "full" when it is reached."""
import math
from datetime import timedelta

import timeutil
from db import execute, in_clause, query_all, query_one
from security import ApiError
from services.settings import get_settings

MAX_DAYS_AHEAD = 7


def ensure_slots(day):
    """Create the day's time windows from the settings the first time they are needed."""
    cfg = get_settings()
    have = {r["start_time"] for r in query_all("SELECT start_time FROM time_slots WHERE slot_date=%s", (day,))}
    start = timeutil.combine(day, cfg["open_time"])
    close = timeutil.combine(day, cfg["close_time"])
    step = timedelta(minutes=cfg["slot_minutes"])
    while start + step <= close:
        if start.strftime("%H:%M") in have:        # keep slots that already exist (e.g. booked ones)
            start += step
            continue
        execute(
            "INSERT INTO time_slots (slot_date, start_time, end_time, capacity) VALUES (%s,%s,%s,%s)",
            (day, start.strftime("%H:%M"), (start + step).strftime("%H:%M"), cfg["slot_capacity"]))
        start += step


def _usage(slot_ids):
    """How many live (not cancelled) orders are booked in each window."""
    if not slot_ids:
        return {}
    rows = query_all(
        f"SELECT slot_id, COUNT(*) AS n FROM orders WHERE status <> 'cancelled' "
        f"AND slot_id IN ({in_clause(len(slot_ids))}) GROUP BY slot_id", slot_ids)
    return {r["slot_id"]: r["n"] for r in rows}


def list_slots(day):
    today = timeutil.today()
    if day < today or day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ApiError(f"You can book a time slot from today up to {MAX_DAYS_AHEAD} days ahead.")
    ensure_slots(day)
    cfg = get_settings()
    earliest = timeutil.now() + timedelta(minutes=cfg["lead_minutes"])
    rows = query_all("SELECT * FROM time_slots WHERE slot_date=%s ORDER BY start_time", (day,))
    used = _usage([r["id"] for r in rows])
    out = []
    for r in rows:
        booked = used.get(r["id"], 0)
        if timeutil.combine(day, r["start_time"]) < earliest:
            state = "past"
        elif booked >= cfg["slot_capacity"]:
            state = "full"
        else:
            state = "open"
        out.append({"id": r["id"], "date": day.isoformat(), "start": r["start_time"], "end": r["end_time"],
                    "booked": booked, "capacity": cfg["slot_capacity"], "state": state, "available": state == "open"})
    return out


def reserve_slot(slot_id=None):
    """Validate a slot inside the caller's transaction. With no slot_id the earliest available slot today is
    assigned automatically. The slot row is locked while the orders are counted, so two customers cannot
    both take the last place."""
    if slot_id is None:
        free = [s for s in list_slots(timeutil.today()) if s["available"]]
        if not free:
            raise ApiError("No pickup time slots are available today. Please choose another day.", 409)
        slot_id = free[0]["id"]
    slot = query_one("SELECT * FROM time_slots WHERE id=%s FOR UPDATE", (slot_id,))
    if not slot:
        raise ApiError("That time slot does not exist.", 404)
    cfg = get_settings()
    if timeutil.combine(slot["slot_date"], slot["start_time"]) < timeutil.now() + timedelta(minutes=cfg["lead_minutes"]):
        raise ApiError("That time slot is no longer available. Please pick a later one.", 409)
    if _usage([slot["id"]]).get(slot["id"], 0) >= cfg["slot_capacity"]:
        raise ApiError("That time slot is full. Please choose another time.", 409)
    return slot


def check_dine_in_capacity(slot_id, ignore_order_id=None):
    """Dine-in orders need a table. One time slot seats at most `dine_in_capacity` dine-in orders (setting, default 4).
    Cancelled orders do not hold a table. When an order is being edited it must not count against itself,
    so pass its id as ignore_order_id. Pickup orders are never limited."""
    cfg = get_settings()
    query_one("SELECT id FROM time_slots WHERE id=%s FOR UPDATE", (slot_id,))     # lock the slot so two people cannot take the last table
    sql = "SELECT COUNT(*) AS n FROM orders WHERE slot_id=%s AND order_type='dine_in' AND status <> 'cancelled'"
    args = [slot_id]
    if ignore_order_id:
        sql += " AND id <> %s"
        args.append(ignore_order_id)
    taken = query_one(sql, args)["n"]
    if taken >= cfg["dine_in_capacity"]:
        raise ApiError(f"No tables are free at that time ({taken} of {cfg['dine_in_capacity']} taken). "
                       "Please choose another time slot or switch to pickup.", 409)


def slot_info(slot_id):
    if not slot_id:
        return None
    s = query_one("SELECT * FROM time_slots WHERE id=%s", (slot_id,))
    if not s:
        return None
    return {"id": s["id"], "date": s["slot_date"].isoformat(), "start": s["start_time"], "end": s["end_time"]}


def queue_status():
    cfg = get_settings()
    active = query_one("SELECT COUNT(*) AS n FROM orders WHERE status IN ('placed','preparing')")["n"]
    wait = math.ceil(active * cfg["avg_prep_minutes"] / cfg["kitchen_stations"])
    load = "low" if wait < 10 else "medium" if wait < 25 else "high"
    return {"active_orders": active, "estimated_wait_minutes": wait, "kitchen_load": load,
            "open_time": cfg["open_time"], "close_time": cfg["close_time"]}
