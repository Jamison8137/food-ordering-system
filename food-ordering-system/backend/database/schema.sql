-- ============================================================================
-- Web-Based Restaurant Food Ordering System  -  MySQL schema (3NF)
-- Create the database first (init_db.py does this for you):
--   CREATE DATABASE food_ordering CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- Table order matters because of foreign keys.
-- Note: order_items keeps a snapshot of item name / price. That is intentional:
-- historical orders must not change when the menu changes.
-- ============================================================================

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  email VARCHAR(150) NOT NULL,
  phone VARCHAR(20),
  password_hash VARCHAR(255) NOT NULL,
  role VARCHAR(10) NOT NULL DEFAULT 'customer',          -- customer | staff | manager
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS categories (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(60) NOT NULL,
  sort_order INT NOT NULL DEFAULT 0,
  UNIQUE (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS extras (                       -- priced add-ons, e.g. extra cheese
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(60) NOT NULL,
  price DECIMAL(10,2) NOT NULL DEFAULT 0,
  is_active TINYINT NOT NULL DEFAULT 1,
  UNIQUE (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS menu_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  category_id INT NOT NULL,
  name VARCHAR(120) NOT NULL,
  description VARCHAR(500),
  price DECIMAL(10,2) NOT NULL,
  image_url VARCHAR(255),
  is_available TINYINT NOT NULL DEFAULT 1,                -- manual In Stock / Sold Out switch
  stock_qty INT NOT NULL DEFAULT 0,
  low_stock_threshold INT NOT NULL DEFAULT 5,
  is_perishable TINYINT NOT NULL DEFAULT 0,               -- eligible for end-of-day discount
  is_vegetarian TINYINT NOT NULL DEFAULT 0,
  is_halal TINYINT NOT NULL DEFAULT 1,
  is_gluten_free TINYINT NOT NULL DEFAULT 0,
  has_spice_option TINYINT NOT NULL DEFAULT 0,
  allergens VARCHAR(255),
  manual_discount_pct DECIMAL(5,2) NULL,                  -- manager override; NULL = follow automatic rules
  is_deleted TINYINT NOT NULL DEFAULT 0,                  -- soft delete keeps order history valid
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (category_id) REFERENCES categories(id),
  INDEX idx_menu_category (category_id),
  INDEX idx_menu_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS discount_rules (               -- automated end-of-day discounting
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL,
  start_time VARCHAR(5) NOT NULL,                         -- 'HH:MM'
  end_time VARCHAR(5) NOT NULL,
  discount_pct DECIMAL(5,2) NOT NULL,
  is_active TINYINT NOT NULL DEFAULT 1,
  force_on TINYINT NOT NULL DEFAULT 0                     -- manager override: apply right now
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS settings (
  skey VARCHAR(50) NOT NULL PRIMARY KEY,
  svalue VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS time_slots (                   -- smart queue / time-slot booking
  id INT AUTO_INCREMENT PRIMARY KEY,
  slot_date DATE NOT NULL,
  start_time VARCHAR(5) NOT NULL,
  end_time VARCHAR(5) NOT NULL,
  capacity INT NOT NULL,
  UNIQUE (slot_date, start_time),
  INDEX idx_slot_date (slot_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS group_orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(8) NOT NULL,
  name VARCHAR(80) NOT NULL,
  host_id INT NOT NULL,
  slot_id INT NULL,
  order_type VARCHAR(10) NOT NULL DEFAULT 'pickup',
  split_mode VARCHAR(10) NOT NULL DEFAULT 'equal',        -- equal | itemized
  status VARCHAR(10) NOT NULL DEFAULT 'open',             -- open | locked | cancelled
  order_id INT NULL,                                      -- set when the host locks the cart
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (code),
  FOREIGN KEY (host_id) REFERENCES users(id),
  FOREIGN KEY (slot_id) REFERENCES time_slots(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS group_members (
  id INT AUTO_INCREMENT PRIMARY KEY,
  group_id INT NOT NULL,
  user_id INT NOT NULL,
  joined_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (group_id, user_id),
  FOREIGN KEY (group_id) REFERENCES group_orders(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS group_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  group_id INT NOT NULL,
  user_id INT NOT NULL,
  menu_item_id INT NOT NULL,
  quantity INT NOT NULL DEFAULT 1,
  customization TEXT,
  FOREIGN KEY (group_id) REFERENCES group_orders(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (menu_item_id) REFERENCES menu_items(id),
  INDEX idx_group_items_group (group_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_no VARCHAR(24) NOT NULL,
  user_id INT NOT NULL,                                   -- customer, or host of a group order
  slot_id INT NULL,
  group_id INT NULL,
  order_type VARCHAR(10) NOT NULL DEFAULT 'pickup',       -- pickup | dine_in
  status VARCHAR(20) NOT NULL DEFAULT 'pending_payment',  -- pending_payment|placed|preparing|ready|completed|cancelled
  subtotal DECIMAL(10,2) NOT NULL,
  discount_total DECIMAL(10,2) NOT NULL DEFAULT 0,
  total DECIMAL(10,2) NOT NULL,
  special_instructions VARCHAR(300),
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (order_no),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (slot_id) REFERENCES time_slots(id),
  FOREIGN KEY (group_id) REFERENCES group_orders(id),
  INDEX idx_orders_status (status),
  INDEX idx_orders_created (created_at),
  INDEX idx_orders_slot (slot_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS order_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  menu_item_id INT NOT NULL,
  added_by INT NULL,                                      -- group member who added the line
  item_name VARCHAR(120) NOT NULL,
  quantity INT NOT NULL,
  unit_price DECIMAL(10,2) NOT NULL,                      -- price before discount
  discount_pct DECIMAL(5,2) NOT NULL DEFAULT 0,
  extras_total DECIMAL(10,2) NOT NULL DEFAULT 0,          -- per unit
  line_total DECIMAL(10,2) NOT NULL,
  customization TEXT,
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  FOREIGN KEY (menu_item_id) REFERENCES menu_items(id),
  INDEX idx_order_items_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS payments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  payer_id INT NOT NULL,
  method VARCHAR(20) NOT NULL,                            -- ewallet | card | online_banking
  amount DECIMAL(10,2) NOT NULL,
  status VARCHAR(10) NOT NULL,                            -- success | failed | refunded
  txn_ref VARCHAR(30) NOT NULL,
  failure_reason VARCHAR(120),
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (txn_ref),
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  FOREIGN KEY (payer_id) REFERENCES users(id),
  INDEX idx_payments_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS group_shares (                 -- bill splitting
  id INT AUTO_INCREMENT PRIMARY KEY,
  group_id INT NOT NULL,
  user_id INT NOT NULL,
  amount DECIMAL(10,2) NOT NULL,
  status VARCHAR(10) NOT NULL DEFAULT 'unpaid',           -- unpaid | paid
  payment_id INT NULL,
  UNIQUE (group_id, user_id),
  FOREIGN KEY (group_id) REFERENCES group_orders(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS order_status_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  status VARCHAR(20) NOT NULL,
  changed_by INT NULL,
  note VARCHAR(120),
  changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  INDEX idx_status_log_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS notifications (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  order_id INT NULL,
  message VARCHAR(255) NOT NULL,
  is_read TINYINT NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_notif_user (user_id, is_read)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================================
-- v5 additions. Every table below is new, so `python init_db.py` (without --reset) creates them
-- on an existing database. Nothing above was altered.
-- ============================================================================

-- Module 3 (Pre-ordering): why and by whom an order was cancelled (one row per cancelled order).
CREATE TABLE IF NOT EXISTS order_cancellations (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  cancelled_by VARCHAR(10) NOT NULL,                      -- customer | kitchen | system
  reason VARCHAR(200),
  cancelled_at DATETIME NOT NULL,
  UNIQUE (order_id),
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 3: one row for every field a customer changed on a paid pre-order (the modification history).
CREATE TABLE IF NOT EXISTS order_modifications (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  field_name VARCHAR(20) NOT NULL,                        -- time_slot | order_type | special_instructions
  old_value VARCHAR(300),
  new_value VARCHAR(300),
  changed_by INT NOT NULL,
  changed_at DATETIME NOT NULL,
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  FOREIGN KEY (changed_by) REFERENCES users(id),
  INDEX idx_order_mod_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 3 / 4: the refund of ONE payment. The payment row itself is never changed; its refund lives here.
-- UNIQUE (payment_id) is what stops a payment from being refunded twice.
CREATE TABLE IF NOT EXISTS refunds (
  id INT AUTO_INCREMENT PRIMARY KEY,
  payment_id INT NOT NULL,
  order_id INT NOT NULL,
  amount DECIMAL(10,2) NOT NULL,
  status VARCHAR(12) NOT NULL,                            -- processing | success | failed
  cancelled_by VARCHAR(10) NOT NULL,                      -- customer | kitchen | system
  reason VARCHAR(200),
  txn_ref VARCHAR(30) NOT NULL,
  created_at DATETIME NOT NULL,
  completed_at DATETIME NULL,
  UNIQUE (payment_id),
  UNIQUE (txn_ref),
  FOREIGN KEY (payment_id) REFERENCES payments(id) ON DELETE CASCADE,
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  INDEX idx_refunds_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 4 (Digital payments): audit log for "deleted" (voided) payment records. See services/payment_records.py.
CREATE TABLE IF NOT EXISTS payment_voids (
  id INT AUTO_INCREMENT PRIMARY KEY,
  payment_id INT NOT NULL,
  voided_by INT NOT NULL,
  reason VARCHAR(200) NOT NULL,
  voided_at DATETIME NOT NULL,
  UNIQUE (payment_id),
  FOREIGN KEY (payment_id) REFERENCES payments(id) ON DELETE CASCADE,
  FOREIGN KEY (voided_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 6 (Sales analytics): saved sales reports (ERD entity SALES_REPORT). The full figures are recalculated
-- from the orders whenever the report is opened or exported, only the headline numbers are saved here.
CREATE TABLE IF NOT EXISTS sales_reports (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,                                   -- manager who saved it
  title VARCHAR(100) NOT NULL,
  report_type VARCHAR(10) NOT NULL,                       -- daily | weekly | monthly
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  total_sales DECIMAL(10,2) NOT NULL DEFAULT 0,
  total_orders INT NOT NULL DEFAULT 0,
  top_item VARCHAR(120),
  peak_hour VARCHAR(5),
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL,
  UNIQUE (title),
  FOREIGN KEY (user_id) REFERENCES users(id),
  INDEX idx_sales_reports_type (report_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 2 (Inventory tracking): raw stock (ERD entity INVENTORY_ITEM).
CREATE TABLE IF NOT EXISTS inventory_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  category VARCHAR(60) NOT NULL,
  quantity DECIMAL(10,2) NOT NULL DEFAULT 0,
  unit VARCHAR(10) NOT NULL,                              -- kg | g | litre | ml | pcs | pack | bottle | box
  reorder_level DECIMAL(10,2) NOT NULL DEFAULT 0,         -- low-stock warning when quantity <= this
  received_date DATE NOT NULL,
  expiry_date DATE NULL,
  is_perishable TINYINT NOT NULL DEFAULT 0,
  usage_per_item DECIMAL(10,3) NOT NULL DEFAULT 0,        -- how much one sold menu item uses (0 = do not deduct)
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL,
  UNIQUE (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Module 2: which menu item is made from which inventory item (ERD relationship MENU_ITEM N - 0..1 INVENTORY_ITEM).
-- A separate table is used, so no ALTER TABLE is needed on an existing menu_items table.
CREATE TABLE IF NOT EXISTS menu_item_inventory (
  menu_item_id INT NOT NULL PRIMARY KEY,
  inventory_item_id INT NOT NULL,
  FOREIGN KEY (menu_item_id) REFERENCES menu_items(id) ON DELETE CASCADE,
  FOREIGN KEY (inventory_item_id) REFERENCES inventory_items(id),
  INDEX idx_mii_inventory (inventory_item_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
