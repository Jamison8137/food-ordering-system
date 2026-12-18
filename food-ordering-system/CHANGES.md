# Changes in v5 (+ v6 merge: time-slot limit)

Upgrade: run `python init_db.py` (NOT `--reset`). Then `python app.py`.
Tests: `cd backend && python -m unittest discover -s tests -t .` -> **151 tests, all passing**.
**Not verified:** MySQL and the browser screens. Everything was tested on SQLite only; the Vue templates were checked for
JavaScript syntax and balanced tags, never opened in a browser.

## 0. v6 merge: time-slot limit restored, Print button fixed
- A time slot now takes at most `slot_capacity` orders (setting, default 6). The 7th order is refused: "That time slot is full. Please choose another time." Slots show "Full" and cannot be picked; cancelling an order frees a place; auto-assign skips full slots; editing a pre-order into a full slot is refused.
- Manager > Settings > "Time slot limits": orders per time slot and dine-in tables per time slot.
- Files: `services/settings.py`, `services/slots.py`, `frontend/js/components.js` (SlotPicker), `frontend/js/pages/staff.js` (Settings), tests (151 pass: the old "a slot never blocks orders" test was replaced by 6 new ones).
- Bug fix: "Print receipt" used `window.print()` inside a Vue template (does not work); now calls a `printPage()` method.
- Existing databases need no reset: capacity is read from the setting, old `time_slots.capacity = 0` values are ignored.
- Report: the "Slot still available? -> Slot Full" step of Place Pre-Order and the Smart Queue flowcharts is true again; no change needed there. Data dictionary: `time_slots.capacity` is filled from the setting `slot_capacity`; settings gains `slot_capacity`.

## 1. New tables (7)
| Table | Purpose | Key columns |
|---|---|---|
| order_cancellations | who cancelled and why | order_id (UNIQUE), cancelled_by customer/kitchen/system, reason, cancelled_at |
| order_modifications | edit history | order_id, field_name (time_slot/order_type/special_instructions), old_value, new_value, changed_by, changed_at |
| refunds | refund of one payment | payment_id (UNIQUE), order_id, amount, status processing/success/failed, cancelled_by, reason, txn_ref, created_at, completed_at |
| payment_voids | audit log of deleted (voided) payment records | payment_id (UNIQUE), voided_by, reason, voided_at |
| sales_reports | saved reports (ERD SALES_REPORT) | user_id, title (UNIQUE), report_type, start_date, end_date, total_sales, total_orders, top_item, peak_hour, created_at, updated_at |
| inventory_items | raw stock (ERD INVENTORY_ITEM) | name (UNIQUE), category, quantity, unit, reorder_level, received_date, expiry_date, is_perishable, usage_per_item |
| menu_item_inventory | menu item made from inventory item | menu_item_id (PK), inventory_item_id |

New setting `dine_in_capacity` (default 4). Behaviour changes: `payments.status` is no longer set to `refunded`; unpaid
cancelled orders are kept (no more purge); cancelling from the kitchen needs a reason.

## 2. New / changed endpoints
- Module 3: `PUT /api/orders/<id>` (edit), `POST /api/orders/<id>/cancel` (optional `reason`; refunds when paid),
  `PUT /api/staff/orders/<id>/status` (cancel now needs `reason`). Order detail now has `refunds`, `cancellation`, `modifications`, `actions`.
- Module 6 (manager): `GET/POST /api/admin/reports/saved`, `GET/PUT/DELETE /api/admin/reports/saved/<id>`, `GET .../<id>/export?format=csv|pdf`.
- Module 4: `GET /api/payments` (staff+manager, search `q`, `method`, `status`), `GET /api/payments/<id>`,
  `PUT /api/payments/<id>/status` (manager), `DELETE /api/payments/<id>` with `{reason}` (manager, void).
- Module 2 (manager): `GET/POST /api/admin/inventory`, `GET/PUT/DELETE /api/admin/inventory/<id>`; dashboard returns `inventory_alerts`.

## 3. New screens
OrderView (edit form, cancel panel, refund table, history table, reasons when buttons are unavailable), Kitchen (reason dialog,
"Edited" badge), Payments (`#/payments`), Inventory (`#/admin/inventory`), Saved reports (`#/admin/reports/saved`),
Settings (Dine-in tables), Dashboard (Inventory alerts card).

## 4. Bug fixes
`/images/` image URLs accepted; Menu/Dashboard tabs no longer always highlighted; notification lastSeen reset on login/logout.

## 5. Decisions to know (and say in the demo)
- **Messages** are exactly as requested. Cancelling an *unpaid* order shows "Order Cancelled – Your order has been successfully cancelled. No payment was taken, so there is nothing to refund." (it must not promise a refund).
- **Payment Delete = void.** Only a FAILED attempt can be deleted; it becomes `voided`, leaves receipts and the default list, and the reason/who/when stay in `payment_voids`. A SUCCESS payment can never be deleted (proof of payment, the refund points at it).
- **Payment Update** allows only failed -> success (gateway timeout later confirmed by the bank). It is refused if the order is no longer pending payment or would be overpaid; it releases the order to the kitchen when fully paid.
- **Group orders**: customer cannot edit them; paid group orders are cancelled and refunded (one refund per payer) by kitchen staff.
- **Saved reports**: daily = 1 day, weekly <= 7 days, monthly <= 31 days; end date not in the future; unique title (case-insensitive); refused when no sales exist. Only headline numbers are stored, details are recalculated when opened (a warning shows if they changed).
- **Inventory**: delete is blocked while a menu item uses the item. Linked menu items take `usage_per_item` off inventory when ordered and put it back on cancel. Menu `stock_qty` and end-of-day discounts are unchanged.
- ERD shows `reorderLevel` but no received date; the code has both. The link uses `menu_item_inventory` instead of an `inventoryID` column in MENU_ITEM (no ALTER TABLE).

## 6. Report changes you must make
**Flowcharts**
- Module 3 "Cancel Pre-Order": replace with: status Pending Payment or Placed? (No -> "cannot cancel" message with reason) -> customer confirms (optional reason) -> status Cancelled, record cancellation (customer), release slot, restore stock -> paid? (Yes -> create refund, sandbox success -> refund success message) -> cancel success message.
- Module 3 NEW "Edit Pre-order (Update)": owner and not group? -> status Placed? -> choose slot/type/instructions -> anything changed? -> slot valid and lead time ok? -> dine-in? table free? -> save, write modification history -> success message.
- Module 3 NEW "View Pre-order Status and Modification History" (retrieve).
- Module 5 / kitchen cancel: add "Enter cancellation reason (required)" before cancelling; record cancellation (kitchen); refund; notify with reason.
- Module 3 "Place Pre-order": add decision "Dine-in and table available?".
- Module 4 Update payment: add transition check (only Failed -> Success), order still pending?, not overpaid?, release order. Module 4 Delete payment: change to "Void failed payment": status Failed? (No -> error "successful payments cannot be deleted") -> reason -> mark voided, write audit log.
- Module 6: flowcharts already match (create/view/update/delete); add "daily/weekly/monthly span limit" to the range check.
- Module 2: Add / View / Update / Delete inventory items: add checks (perishable needs expiry, expiry not before received, unique name), warnings (low stock, expiring in 3 days, expired), delete blocked when a menu item uses it.

**ERD / 3NF / data dictionary / class diagram**: add the 7 tables above with their columns; add relationships
ORDERS 1-0..1 ORDER_CANCELLATION, ORDERS 1-N ORDER_MODIFICATION (USERS 1-N), PAYMENT 1-0..1 REFUND (REFUND N-1 ORDERS),
PAYMENT 1-0..1 PAYMENT_VOID (USERS 1-N), INVENTORY_ITEM 1-N MENU_ITEM through MENU_ITEM_INVENTORY (replace the `inventoryID` FK in MENU_ITEM),
SALES_REPORT with createdAt/updatedAt. INVENTORY_ITEM gets receivedDate, usagePerItem, createdAt, updatedAt. PAYMENT.paymentStatus values: success, failed, voided (refund status lives in REFUND). Add setting `dine_in_capacity`.

## 7. Manual click-through (manager@restaurant.com / Manager@123, staff@restaurant.com / Staff@123, customer@example.com / Customer@123)
1. Customer: order, pay, open the order -> Edit pre-order (change slot, Dine in, note) -> exact "Pre-order Updated" message, history table shows old/new.
2. Staff: Kitchen shows "Edited" badge. Set Settings -> Dine-in tables to 1, then try a second dine-in order in the same slot -> "No tables are free".
3. Customer: Cancel order with a reason -> two messages (cancelled + refund), Refund table shows RFD reference, payment line still "success".
4. Kitchen: Cancel on a paid order -> reason dialog (empty reason refused) -> customer Alerts show the kitchen reason + refund.
5. Customer: pay with "decline" outcome -> Manager: Payments -> search the order -> Mark success (order goes to kitchen) / Delete a failed attempt (reason).
6. Manager: Reports -> Saved reports -> create, view, edit, export, delete. Inventory -> add item with menu link, order the menu item, quantity drops; try deleting a linked item (blocked).
