# Web-Based Restaurant Food Ordering System

AMCS2194 mini project prototype.

| Layer | Technology |
|---|---|
| Frontend | Vue 3 (loaded from a CDN, no build step) with Vue Router, Chart.js, QR code library |
| Backend | Python 3.10+ with Flask (REST API under `/api`) |
| Database | MySQL (XAMPP or MySQL Server) through PyMySQL |

Flask also serves the Vue files, so **one command runs the whole system**.

## 1. Setup (about 5 minutes)

1. Start MySQL (XAMPP control panel: Start next to MySQL).
2. Open a terminal in the `backend` folder:

```bash
python -m venv venv
venv\Scripts\activate            # Windows      (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
python init_db.py                # creates the database, tables and demo data
python app.py                    # starts the system
```

3. Open **http://127.0.0.1:5000**

`init_db.py --reset` deletes everything and rebuilds the demo data.
If your MySQL has a password, set it first: `set DB_PASSWORD=yourpassword` (Windows) or `export DB_PASSWORD=yourpassword`.
Other settings (`DB_HOST`, `DB_USER`, `DB_NAME`, `SECRET_KEY`, `PORT`) work the same way, see `backend/config.py`.

The page loads Vue from unpkg.com, so the browser needs internet access.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Manager | manager@restaurant.com | Manager@123 |
| Kitchen staff | staff@restaurant.com | Staff@123 |
| Superadmin | superadmin@restaurant.com | Super@123 |
| Customer | customer@example.com | Customer@123 |
| Customers for group orders | aina@example.com, daniel@example.com | Customer@123 |

### Roles

| Role | Can do |
|---|---|
| Customer | Browse, cart, orders, group orders, delete own account (My account) |
| Kitchen staff | Kitchen screen only. No menu, cart or orders pages |
| Manager | Everything a customer can order, plus dashboard, menu, extras, discounts, reports, and create / edit / delete **kitchen staff** |
| Superadmin | Everything a manager can do, plus create / edit / delete **managers** |

An existing database gets the superadmin account when you run `python init_db.py` again (no reset needed).

Cancelled orders that were never paid are deleted instead of being kept as `cancelled` rows. Paid orders that get cancelled and refunded are kept for the sales records. Accounts that already appear in orders are anonymised on delete ("Deleted user") so receipts and reports stay correct.

### Trying the unique functions

- **Smart queue and time slots**: add food, open the cart, pick a time. Each time shows how many orders are in its queue. A slot never refuses an order; only times that are too soon are greyed out.
- **Group ordering and bill splitting**: log in as the customer, Group order > Create. Open the link in a private window as Aina, add items, then lock as host and pay each share.
- **End-of-day discount**: Manager > Discounts. Tick "Apply right now" to see 30% off on fresh items (marked with "Fresh item" in the menu editor) without waiting for 20:30.
- **Payment failure and retry**: on the payment page choose "Bank declines the payment" (sandbox outcome). The order is kept and you can retry without a duplicate order.

## 2. Where each requirement in the report lives

| Requirement (Chapter 2) | Backend | Frontend |
|---|---|---|
| User authentication and account management | `routes/auth.py`, `security.py` | `pages/auth.js` |
| Menu browsing and search (category, dietary, keyword) | `routes/menu.py` | `components.js` MenuBrowser |
| Cart and price calculation, customizations | `services/pricing.py`, `/api/cart/price` | `pages/ordering.js` CartView, `ItemModal` |
| Smart time-slot and pickup booking (unique 1) | `services/slots.py` | `components.js` SlotPicker |
| Group pre-ordering and bill splitting (unique 2) | `routes/groups.py` | `pages/groups.js` |
| Payment processing | `services/payments.py`, `routes/orders.py` | PayView, `PayPanel` |
| Menu and inventory updates | `routes/admin.py` | `pages/staff.js` AdminMenuView |
| Automated end-of-day discounting (unique 3) | `pricing.auto_discount_pct`, `/api/admin/discount-rules` | DiscountsView |
| Order status pipeline | `services/orders.py`, `routes/staff.py` | KitchenView, OrderView |
| **Module 3** Edit pre-order, cancel with refund, modification history | `services/orders.py` (`edit_order`, `cancel_order`), `services/refunds.py`, `routes/orders.py` | `pages/ordering.js` OrderView, KitchenView (reason dialog, Edited badge) |
| **Module 4** Payment records: search, update status, delete (void) | `services/payment_records.py`, `routes/payments.py` | `pages/payments.js` |
| **Module 6** Saved sales reports (create, view, update, delete, export) | `services/saved_reports.py`, `routes/saved_reports.py` | `pages/savedreports.js` |
| **Module 2** Inventory items with low-stock and expiry warnings | `services/inventory.py`, `routes/inventory.py` | `pages/inventory.js`, dashboard card |
| Sales analytics and report export (PDF/CSV) | `services/reports.py` | DashboardView, ReportsView |
| Interactive menu with photos, availability tags, allergens, discount badges | `pricing.public_item` | MenuBrowser |
| Real-time group cart view with payment status | `group_view()` in `routes/groups.py` | GroupView (refreshes every 4 s) |
| Kitchen order screen, colour-coded by urgency | `orders.kitchen_orders` | KitchenView |
| Operator analytics dashboard, inventory toggles | `/api/admin/dashboard` | DashboardView |
| Automated customer alerts | `orders.notify`, `/api/notifications` | toasts + Alerts page (polls every 6 s) |
| Data input validation, sanitization | `security.py` (`clean_text`, `to_int` ...), parameterized SQL everywhere | HTML5 validation + Vue output escaping |
| Time-slot booking | `slots.reserve_slot`, `list_slots` | SlotPicker (no order limit per slot) |
| Payment verification control | `payments.release_if_fully_paid` | |
| Inventory and expiry control | `pricing.take_stock`, discount rules | |
| Role-based access control | `security.login_required` | router guards in `app.js` |

| Non-functional requirement | How it is met |
|---|---|
| Fault tolerance: failed payment keeps the cart, retry without duplicates | A failed attempt is stored but the order stays `pending_payment`; a paid order rejects a second payment (HTTP 409) |
| Passwords hashed | bcrypt when installed (it is in `requirements.txt`), otherwise PBKDF2 |
| HTTPS/TLS | Put the app behind HTTPS in production (nginx, Caddy, or a hosting platform). Flask itself runs plain HTTP |
| SQL injection | Only parameterized queries; table and column names never come from user input |
| XSS | HTML tags stripped on input, Vue escapes all output |
| Modularity | Separate blueprints (auth, menu, orders, groups, staff, admin, saved_reports, payments, inventory) and services (pricing, slots, orders, payments, reports) |
| Daily backups, RPO and RTO | `backend/backup_db.py` plus a scheduled task (see the file header) |
| Response times, 500 users, 99.5% uptime | Targets that need load testing and production hosting. The prototype uses indexed queries and one short transaction per request, but these figures were **not** measured |
| Mobile responsive, accessible | Responsive CSS, 44 px touch targets, visible focus, labels, skip link |

### Upgrading from v4 (new tables)
Run `python init_db.py` once. It adds the new tables (`order_cancellations`, `order_modifications`, `refunds`, `payment_voids`,
`sales_reports`, `inventory_items`, `menu_item_inventory`) and some demo inventory without touching your data.
**Do NOT use `--reset`**, it wipes everything. New setting: `dine_in_capacity` (tables per time slot, default 4, Settings page).

## 3. Tests

```bash
cd backend
python -m unittest discover -s tests -t . -v
```

146 tests cover every area above (`test_api.py` original areas, `test_preorder.py` Module 3, `test_reports_saved.py` Module 6, `test_payment_records.py` Module 4, `test_inventory.py` Module 2 and the bug fixes). They run against SQLite through `tests/sqlite_shim.py`, which only exists so the tests work without a MySQL server. The real application always uses MySQL.

## 4. Design decisions worth mentioning in the report

- **One order per group, one payment per person.** Locking the group cart creates a single order and stores each person's share in `group_shares`. The order reaches the kitchen only when every share is paid.
- **Bill splitting in whole cents.** Equal split gives leftover cents to the host, so shares always add up to the total exactly.
- **Stock and time slot are reserved when the order is created** and released if payment is not completed within 10 minutes (setting), so unpaid orders cannot block real customers.
- **Price snapshot in `order_items`.** Past orders keep their original names and prices when the menu changes. Deleting a menu item only hides it.
- **Sandbox payment gateway.** `services/payments.py` is the one place to replace with a real provider (for example Billplz or Stripe). Card numbers are never collected by this system.
- **Alerts use polling** (every few seconds) to keep the code simple. WebSockets or Server-Sent Events would be the upgrade for true push.

## 5. Folder map

```
backend/
  app.py            start here (Flask app + static files)
  init_db.py        create database, tables, demo data
  database/schema.sql
  routes/           API endpoints (auth, menu, orders, groups, staff, admin, saved_reports, payments, inventory)
  services/         business logic (pricing, slots, orders, payments, reports, settings)
  security.py       login tokens, roles, validation
  backup_db.py      daily backup script
  tests/            API tests
frontend/
  index.html  css/style.css
  js/app.js (router + layout)  js/api.js  js/store.js  js/components.js  js/pages/*.js
```
