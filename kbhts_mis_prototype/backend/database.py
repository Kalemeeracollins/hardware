"""
Data Access Layer (Tier 3) for KBHTS MIS.
Defines the 12 normalized 3NF SQLite tables matching the project ERD
and seeds realistic Ugandan hardware, timber, supplier, contractor,
and 6-month historical transaction records for demonstration and analytics.
"""
import hashlib
import os
import sqlite3
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "kbhts_mis.db")


def hash_password(password: str) -> str:
    """Return salted SHA-256 hash using deterministic application salt for prototype portability."""
    salted = f"kbhts_ug_2026::{password}".encode("utf-8")
    return hashlib.sha256(salted).hexdigest()


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('director','manager','sales_clerk','storekeeper','contractor')),
    department TEXT NOT NULL,
    phone TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_name TEXT NOT NULL,
    contact_person TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL,
    location TEXT NOT NULL,
    tin_number TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL DEFAULT 3
);

CREATE TABLE IF NOT EXISTS products (
    product_id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(category_id),
    preferred_supplier_id INTEGER NOT NULL REFERENCES suppliers(supplier_id),
    sku TEXT NOT NULL UNIQUE,
    product_name TEXT NOT NULL,
    unit_of_measure TEXT NOT NULL,
    unit_cost_ugx REAL NOT NULL CHECK(unit_cost_ugx >= 0),
    selling_price_ugx REAL NOT NULL CHECK(selling_price_ugx >= 0),
    stock_qty INTEGER NOT NULL DEFAULT 0 CHECK(stock_qty >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 10,
    yard_location TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(user_id),
    customer_name TEXT NOT NULL,
    customer_type TEXT NOT NULL CHECK(customer_type IN ('Walk-in','Contractor','Institution')),
    phone TEXT NOT NULL,
    email TEXT DEFAULT '',
    location TEXT NOT NULL,
    credit_limit_ugx REAL NOT NULL DEFAULT 0,
    current_balance_ugx REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sales_orders (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    invoice_number TEXT NOT NULL UNIQUE,
    sale_date TEXT NOT NULL,
    due_date TEXT,
    sale_type TEXT NOT NULL CHECK(sale_type IN ('Sale','Proforma')),
    payment_method TEXT NOT NULL,
    payment_status TEXT NOT NULL CHECK(payment_status IN ('Paid','Partial','Credit','Quote')),
    subtotal_ugx REAL NOT NULL,
    vat_ugx REAL NOT NULL,
    total_ugx REAL NOT NULL,
    amount_paid_ugx REAL NOT NULL DEFAULT 0,
    dispatch_status TEXT NOT NULL DEFAULT 'Pending' CHECK(dispatch_status IN ('Pending','Dispatched','Collected')),
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sale_items (
    sale_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales_orders(sale_id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit_price_ugx REAL NOT NULL,
    unit_cost_ugx REAL NOT NULL,
    line_total_ugx REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(supplier_id),
    created_by INTEGER NOT NULL REFERENCES users(user_id),
    po_number TEXT NOT NULL UNIQUE,
    order_date TEXT NOT NULL,
    expected_date TEXT NOT NULL,
    received_date TEXT,
    status TEXT NOT NULL CHECK(status IN ('Draft','Approved','Received','Cancelled')),
    total_cost_ugx REAL NOT NULL DEFAULT 0,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_items (
    po_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(po_id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    qty_ordered INTEGER NOT NULL CHECK(qty_ordered > 0),
    qty_received INTEGER NOT NULL DEFAULT 0,
    unit_cost_ugx REAL NOT NULL,
    line_cost_ugx REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER REFERENCES sales_orders(sale_id),
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    received_by INTEGER NOT NULL REFERENCES users(user_id),
    payment_date TEXT NOT NULL,
    amount_ugx REAL NOT NULL CHECK(amount_ugx > 0),
    method TEXT NOT NULL CHECK(method IN ('Cash','MTN MoMo','Airtel Money','Bank Transfer')),
    reference_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_movements (
    movement_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    movement_type TEXT NOT NULL CHECK(movement_type IN ('Sale Out','PO Receipt','Damage/Offcut','Adjustment')),
    qty_change INTEGER NOT NULL,
    reference_doc TEXT NOT NULL,
    movement_date TEXT NOT NULL,
    remarks TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(user_id),
    action TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    entity_id INTEGER,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def init_db(db_path: str = DB_PATH, force_reseed: bool = False) -> None:
    if force_reseed and os.path.exists(db_path):
        os.remove(db_path)

    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            _seed_data(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_data(conn: sqlite3.Connection) -> None:
    now = datetime(2026, 12, 2, 10, 0, 0)

    # 1. Users (5 distinct roles matching Use Case Diagram)
    users = [
        ("Sarah Namukasa", "director", hash_password("Director@2026"), "director", "Executive Management", "+256 772 410200"),
        ("David Ssemakula", "manager", hash_password("Manager@2026"), "manager", "Operations & Procurement", "+256 701 552190"),
        ("Grace Nakato", "sales", hash_password("Sales@2026"), "sales_clerk", "Sales & POS Counter", "+256 774 881034"),
        ("Moses Kiggundu", "store", hash_password("Store@2026"), "storekeeper", "Inventory & Timber Yard", "+256 752 330912"),
        ("Eng. Peter Mugisha", "contractor", hash_password("Client@2026"), "contractor", "External Contractor", "+256 782 904411"),
    ]
    conn.executemany(
        "INSERT INTO users (full_name, username, password_hash, role, department, phone) VALUES (?,?,?,?,?,?)",
        users,
    )

    # 2. Categories
    categories = [
        ("Structural & Treated Timber", "Cypress, Pine, Eucalyptus poles, marine boards, and shuttering timber"),
        ("Cement & Masonry", "Portland Pozzolana cement, lime, damp-proof membrane, and masonry binders"),
        ("Roofing & Steel Bars", "Prepainted iron sheets, Y12/Y16 deformed bars, binding wire, and roofing nails"),
        ("Plumbing & Sanitary", "PVC pressure pipes, HDPE tanks, brass gate valves, and sanitary fittings"),
        ("Paints, Electrical & Tools", "Weatherguard paints, twin-and-earth cables, wheelbarrows, and site tools"),
    ]
    conn.executemany("INSERT INTO categories (category_name, description) VALUES (?,?)", categories)

    # 3. Suppliers
    suppliers = [
        ("Budongo & Fort Portal Timber Millers", "Joseph Kahwa", "+256 772 612098", "orders@budongomills.ug", "Fort Portal / Ndeeba Depot", "1004589211", 4),
        ("Hima Cement Distributors (Kampala)", "Alice Birungi", "+256 702 334100", "sales@himadist-kla.ug", "6th Street Industrial Area, Kampala", "1000234890", 2),
        ("Roofings Group Uganda Ltd", "Ronald Kato", "+256 312 200900", "trade@roofings.co.ug", "Lubowa / Namanve Industrial Park", "1000112233", 2),
        ("Gentex Plastics & Plumbing Works", "Samuel Okello", "+256 753 778120", "supply@gentexplastics.ug", "Kawempe Industrial Zone, Kampala", "1003491822", 3),
        ("Kansai Plascon & Hardware Imports", "Brenda Nansubuga", "+256 776 445890", "b2b@plascon-ug.com", "Ntinda Industrial Park, Kampala", "1000991144", 3),
    ]
    conn.executemany(
        "INSERT INTO suppliers (supplier_name, contact_person, phone, email, location, tin_number, lead_time_days) VALUES (?,?,?,?,?,?,?)",
        suppliers,
    )

    # 4. Products (16 realistic Ugandan SKUs — some deliberately near/below reorder for live tactical alerts!)
    products = [
        (1, 1, "TMB-CYP-4X2", "Treated Cypress Timber 4x2 (14ft)", "Piece", 11500, 16500, 210, 80, "Timber Shed A1"),
        (1, 1, "TMB-PIN-6X1", "Seasoned Pine Fascia 6x1 (14ft)", "Piece", 13000, 18500, 52, 60, "Timber Shed A2"),
        (1, 1, "TMB-MAR-18M", "Marine Plywood Board 18mm (8x4ft)", "Sheet", 78000, 105000, 38, 25, "Timber Shed A3"),
        (1, 1, "TMB-EUC-POL", "Treated Eucalyptus Scaffolding Pole (16ft)", "Pole", 14000, 20000, 145, 50, "Open Yard A4"),
        (2, 2, "CEM-HIM-32N", "Hima Cement 32.5N (50kg Bag)", "Bag", 27500, 31500, 42, 120, "Cement Bay B1"),
        (2, 2, "CEM-TOR-42N", "Tororo Cement 42.5N PowerPlus (50kg)", "Bag", 29500, 34000, 165, 100, "Cement Bay B2"),
        (2, 2, "MAS-DPM-ROL", "Damp Proof Course (DPM) Heavy Roll 20m", "Roll", 42000, 56000, 28, 15, "Cement Bay B3"),
        (3, 3, "ROF-G28-MAR", "Roofings Gauge-28 Prepainted Sheet (3m Maroon)", "Sheet", 39000, 48500, 190, 70, "Steel Rack C1"),
        (3, 3, "STL-Y12-BAR", "Deformed Steel Rebar Y12 (12m)", "Length", 33500, 41000, 35, 60, "Steel Rack C2"),
        (3, 3, "STL-Y16-BAR", "Deformed Steel Rebar Y16 (12m)", "Length", 59000, 71000, 88, 40, "Steel Rack C2"),
        (3, 3, "ROF-NAL-5KG", "Umbrella Roofing Nails 5kg Box", "Box", 22000, 29500, 48, 20, "Counter Shelf C4"),
        (4, 4, "PLM-PVC-4IN", "Gentex PVC Drainage Pipe 4-inch (6m)", "Length", 24000, 33000, 74, 30, "Plumbing Store D1"),
        (4, 4, "PLM-TNK-5KL", "Crestank Water Storage Tank 5,000L", "Unit", 1250000, 1520000, 5, 4, "Open Yard D3"),
        (5, 5, "PNT-PLS-20L", "Plascon Weatherguard Emulsion 20L (Cream)", "Bucket", 215000, 265000, 14, 18, "Paint Store E1"),
        (5, 5, "ELC-TWE-25M", "2.5mm Twin & Earth Copper Cable (100m Roll)", "Roll", 185000, 232000, 22, 15, "Electrical Bay E2"),
        (5, 5, "TOL-WHB-HVY", "Heavy-Duty Steel Wheelbarrow", "Unit", 135000, 175000, 19, 10, "Showroom Floor E3"),
    ]
    conn.executemany(
        """INSERT INTO products (category_id, preferred_supplier_id, sku, product_name,
           unit_of_measure, unit_cost_ugx, selling_price_ugx, stock_qty, reorder_level, yard_location)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        products,
    )

    # 5. Customers (Walk-in + 5 Contractors/Institutions spanning Kampala, Wakiso, Entebbe, Mukono, Kira)
    customers = [
        (None, "Walk-in Cash Customer", "Walk-in", "+256 700 000000", "", "Ndeeba / Kampala", 0, 0),
        (5, "Mugisha & Sons Civil Contractors", "Contractor", "+256 782 904411", "pmugisha@mugishacivil.ug", "Wakiso Town / Entebbe Rd", 25000000, 0),
        (None, "Kira Crest Developers Ltd", "Contractor", "+256 772 318900", "procurement@kiracrest.ug", "Kira Municipality", 35000000, 0),
        (None, "Entebbe Lakeside Builders Co-op", "Contractor", "+256 752 889120", "accounts@entebbebuilders.ug", "Entebbe / Kajjansi", 18000000, 0),
        (None, "St. Francis Vocational School Project", "Institution", "+256 704 511200", "bursar@stfrancisvoc.ac.ug", "Mukono District", 30000000, 0),
        (None, "Lubaga Timber & Joinery Masons", "Contractor", "+256 779 652310", "lubagajoinery@gmail.com", "Rubaga Division, Kampala", 10000000, 0),
    ]
    conn.executemany(
        """INSERT INTO customers (user_id, customer_name, customer_type, phone, email, location, credit_limit_ugx, current_balance_ugx)
           VALUES (?,?,?,?,?,?,?,?)""",
        customers,
    )

    # Helper to compute pricing and insert historical sales across Jul–Dec 2026
    prod_rows = {r["sku"]: dict(r) for r in conn.execute("SELECT * FROM products").fetchall()}

    historical_orders = [
        # (days_ago, cust_id, user_id, inv_no, sale_type, method, status, paid_ratio, dispatch, items[(sku, qty)])
        (135, 2, 3, "INV-2026-0701", "Sale", "Bank Transfer", "Paid", 1.0, "Dispatched", [("TMB-CYP-4X2", 180), ("CEM-HIM-32N", 120), ("ROF-G28-MAR", 90)]),
        (120, 1, 3, "INV-2026-0718", "Sale", "Cash", "Paid", 1.0, "Collected", [("CEM-TOR-42N", 40), ("TOL-WHB-HVY", 3), ("PNT-PLS-20L", 6)]),
        (105, 3, 3, "INV-2026-0804", "Sale", "Credit", "Partial", 0.45, "Dispatched", [("ROF-G28-MAR", 160), ("TMB-CYP-4X2", 220), ("ROF-NAL-5KG", 15)]),
        (92, 4, 3, "INV-2026-0821", "Sale", "MTN MoMo", "Paid", 1.0, "Dispatched", [("STL-Y12-BAR", 110), ("STL-Y16-BAR", 65), ("CEM-HIM-32N", 150)]),
        (74, 5, 3, "INV-2026-0909", "Sale", "Bank Transfer", "Paid", 1.0, "Dispatched", [("TMB-MAR-18M", 45), ("PLM-TNK-5KL", 3), ("PLM-PVC-4IN", 60)]),
        (68, 6, 3, "INV-2026-0919", "Sale", "Credit", "Credit", 0.0, "Dispatched", [("TMB-PIN-6X1", 120), ("TMB-CYP-4X2", 95), ("TMB-MAR-18M", 20)]),
        (48, 2, 3, "INV-2026-1006", "Sale", "Credit", "Partial", 0.50, "Dispatched", [("ROF-G28-MAR", 140), ("STL-Y12-BAR", 95), ("CEM-TOR-42N", 130)]),
        (36, 1, 3, "INV-2026-1022", "Sale", "Airtel Money", "Paid", 1.0, "Collected", [("ELC-TWE-25M", 12), ("PNT-PLS-20L", 8), ("PLM-PVC-4IN", 25)]),
        (21, 3, 3, "INV-2026-1105", "Sale", "Credit", "Credit", 0.0, "Dispatched", [("TMB-EUC-POL", 110), ("CEM-HIM-32N", 140), ("STL-Y16-BAR", 50)]),
        (12, 4, 3, "INV-2026-1119", "Sale", "Credit", "Partial", 0.60, "Dispatched", [("TMB-CYP-4X2", 140), ("ROF-G28-MAR", 80), ("MAS-DPM-ROL", 14)]),
        (5, 5, 3, "INV-2026-1127", "Sale", "Bank Transfer", "Paid", 1.0, "Pending", [("PLM-TNK-5KL", 2), ("PLM-PVC-4IN", 40), ("CEM-TOR-42N", 80)]),
        (2, 2, 3, "QT-2026-1130", "Proforma", "Quote", "Quote", 0.0, "Pending", [("TMB-CYP-4X2", 100), ("ROF-G28-MAR", 60), ("CEM-HIM-32N", 80)]),
    ]

    for idx, (days_ago, cust_id, user_id, inv_no, s_type, method, status, paid_ratio, dispatch, items) in enumerate(historical_orders, start=1):
        s_dt = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
        due_dt = (now - timedelta(days=days_ago) + timedelta(days=30)).strftime("%Y-%m-%d")
        total = sum(prod_rows[sku]["selling_price_ugx"] * qty for sku, qty in items)
        subtotal = round(total / 1.18, 2)
        vat = round(total - subtotal, 2)
        paid = round(total * paid_ratio, 2)

        cur = conn.execute(
            """INSERT INTO sales_orders (customer_id, user_id, invoice_number, sale_date, due_date, sale_type,
               payment_method, payment_status, subtotal_ugx, vat_ugx, total_ugx, amount_paid_ugx, dispatch_status, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cust_id, user_id, inv_no, s_dt, due_dt, s_type, method, status, subtotal, vat, total, paid, dispatch,
             "Seeded baseline order for MIS trend & aging analytics"),
        )
        sale_id = cur.lastrowid

        for sku, qty in items:
            p = prod_rows[sku]
            line_total = p["selling_price_ugx"] * qty
            conn.execute(
                """INSERT INTO sale_items (sale_id, product_id, quantity, unit_price_ugx, unit_cost_ugx, line_total_ugx)
                   VALUES (?,?,?,?,?,?)""",
                (sale_id, p["product_id"], qty, p["selling_price_ugx"], p["unit_cost_ugx"], line_total),
            )
            if s_type == "Sale":
                conn.execute(
                    """INSERT INTO stock_movements (product_id, user_id, movement_type, qty_change, reference_doc, movement_date, remarks)
                       VALUES (?,?,?,?,?,?,?)""",
                    (p["product_id"], user_id, "Sale Out", -qty, inv_no, s_dt, "Counter & Yard sale dispatch"),
                )

        if s_type == "Sale" and paid > 0:
            pay_method = method if method in ("Cash", "MTN MoMo", "Airtel Money", "Bank Transfer") else "Bank Transfer"
            conn.execute(
                """INSERT INTO payments (sale_id, customer_id, received_by, payment_date, amount_ugx, method, reference_code)
                   VALUES (?,?,?,?,?,?,?)""",
                (sale_id, cust_id, user_id, s_dt, paid, pay_method, f"REF-{inv_no}"),
            )

        if s_type == "Sale" and total > paid:
            owed = total - paid
            conn.execute("UPDATE customers SET current_balance_ugx = current_balance_ugx + ? WHERE customer_id = ?", (owed, cust_id))

    # 6. Purchase Orders (1 Received, 1 Approved awaiting Yard GRN!)
    po1_date = (now - timedelta(days=14)).strftime("%Y-%m-%d")
    po1_exp = (now - timedelta(days=11)).strftime("%Y-%m-%d")
    po1_rec = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    p_hima = prod_rows["CEM-HIM-32N"]
    cur = conn.execute(
        """INSERT INTO purchase_orders (supplier_id, created_by, po_number, order_date, expected_date, received_date, status, total_cost_ugx, notes)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (2, 2, "PO-2026-041", po1_date, po1_exp, po1_rec, "Received", 200 * p_hima["unit_cost_ugx"], "Restocked Industrial Area cement batch"),
    )
    po1_id = cur.lastrowid
    conn.execute(
        "INSERT INTO purchase_items (po_id, product_id, qty_ordered, qty_received, unit_cost_ugx, line_cost_ugx) VALUES (?,?,?,?,?,?)",
        (po1_id, p_hima["product_id"], 200, 200, p_hima["unit_cost_ugx"], 200 * p_hima["unit_cost_ugx"]),
    )

    # Approved PO ready for Storekeeper GRN live demo!
    po2_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    po2_exp = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    p_y12 = prod_rows["STL-Y12-BAR"]
    p_pine = prod_rows["TMB-PIN-6X1"]
    cur2 = conn.execute(
        """INSERT INTO purchase_orders (supplier_id, created_by, po_number, order_date, expected_date, status, total_cost_ugx, notes)
           VALUES (?,?,?,?,?,?,?,?)""",
        (3, 2, "PO-2026-042", po2_date, po2_exp, "Approved", 100 * p_y12["unit_cost_ugx"], "Urgent Y12 deformed steel replenishment from Roofings"),
    )
    po2_id = cur2.lastrowid
    conn.execute(
        "INSERT INTO purchase_items (po_id, product_id, qty_ordered, qty_received, unit_cost_ugx, line_cost_ugx) VALUES (?,?,?,?,?,?)",
        (po2_id, p_y12["product_id"], 100, 0, p_y12["unit_cost_ugx"], 100 * p_y12["unit_cost_ugx"]),
    )

    cur3 = conn.execute(
        """INSERT INTO purchase_orders (supplier_id, created_by, po_number, order_date, expected_date, status, total_cost_ugx, notes)
           VALUES (?,?,?,?,?,?,?,?)""",
        (1, 2, "PO-2026-043", po2_date, (now + timedelta(days=3)).strftime("%Y-%m-%d"), "Draft", 120 * p_pine["unit_cost_ugx"], "Fort Portal seasoned pine batch pending manager approval"),
    )
    po3_id = cur3.lastrowid
    conn.execute(
        "INSERT INTO purchase_items (po_id, product_id, qty_ordered, qty_received, unit_cost_ugx, line_cost_ugx) VALUES (?,?,?,?,?,?)",
        (po3_id, p_pine["product_id"], 120, 0, p_pine["unit_cost_ugx"], 120 * p_pine["unit_cost_ugx"]),
    )

    # 7. Seed initial Audit Logs
    audit_entries = [
        (1, "SYSTEM_INIT", "DATABASE", 0, "Initialized KBHTS 3NF MIS database with 6-month baseline records", now.strftime("%Y-%m-%d %H:%M:%S")),
        (2, "APPROVE_PO", "PURCHASE_ORDERS", po2_id, "Approved PO-2026-042 for 100 lengths of Y12 Steel Rebar", (now - timedelta(hours=14)).strftime("%Y-%m-%d %H:%M:%S")),
        (3, "CREATE_QUOTE", "SALES_ORDERS", 12, "Issued Proforma Quote QT-2026-1130 to Mugisha & Sons Civil Contractors", (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")),
    ]
    conn.executemany(
        "INSERT INTO audit_logs (user_id, action, entity_name, entity_id, details, created_at) VALUES (?,?,?,?,?,?)",
        audit_entries,
    )
