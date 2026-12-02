"""
Application Logic & MIS Decision Engine (Tier 2) for KBHTS MIS.
Handles authentication, RBAC enforcement, ACID POS/Credit transactions,
yard stock & GRN receiving, tactical reorder/aging analytics,
strategic margin/expansion insights, and URA VAT compliance exports.
"""
import csv
import io
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from backend.database import DB_PATH, get_connection, hash_password

# In-memory token store (token -> user dict)
ACTIVE_SESSIONS: Dict[str, Dict[str, Any]] = {}


class ServiceError(Exception):
    """Domain validation or authorization error mapped cleanly to HTTP 4xx."""

    def __init__(self, message: str, status_code: int = 400, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _log_audit(conn, user_id: Optional[int], action: str, entity_name: str, entity_id: Optional[int], details: str) -> None:
    conn.execute(
        "INSERT INTO audit_logs (user_id, action, entity_name, entity_id, details, created_at) VALUES (?,?,?,?,?,?)",
        (user_id, action, entity_name, entity_id, details, _now_str()),
    )


def authenticate_user(username: str, password: str, db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT user_id, full_name, username, password_hash, role, department, phone, is_active FROM users WHERE username = ?",
            (username.strip().lower(),),
        ).fetchone()
        if not row or not row["is_active"] or row["password_hash"] != hash_password(password):
            raise ServiceError("Invalid username or password.", status_code=401)

        user_data = {
            "user_id": row["user_id"],
            "full_name": row["full_name"],
            "username": row["username"],
            "role": row["role"],
            "department": row["department"],
            "phone": row["phone"],
        }
        # Attach linked customer_id for contractor portal users
        if row["role"] == "contractor":
            cust = conn.execute("SELECT customer_id FROM customers WHERE user_id = ?", (row["user_id"],)).fetchone()
            user_data["customer_id"] = cust["customer_id"] if cust else None

        token = secrets.token_hex(24)
        ACTIVE_SESSIONS[token] = user_data
        _log_audit(conn, row["user_id"], "LOGIN", "USERS", row["user_id"], f"User '{row['username']}' signed in ({row['role']})")
        conn.commit()
        return {"token": token, "user": user_data}
    finally:
        conn.close()


def get_session_user(token: Optional[str]) -> Dict[str, Any]:
    if not token or token not in ACTIVE_SESSIONS:
        raise ServiceError("Authentication required or session expired.", status_code=401)
    return ACTIVE_SESSIONS[token]


def logout_user(token: Optional[str]) -> None:
    if token and token in ACTIVE_SESSIONS:
        ACTIVE_SESSIONS.pop(token, None)


def require_roles(user: Dict[str, Any], allowed: Tuple[str, ...]) -> None:
    if user["role"] not in allowed:
        raise ServiceError(f"Role '{user['role']}' is not authorized for this action.", status_code=403)


# ---------------------------------------------------------------------------
# Inventory & Yard Management
# ---------------------------------------------------------------------------
def list_products(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT p.*, c.category_name, s.supplier_name, s.lead_time_days,
                   ROUND(((p.selling_price_ugx - p.unit_cost_ugx) / NULLIF(p.selling_price_ugx, 0)) * 100, 1) AS margin_pct,
                   CASE
                       WHEN p.stock_qty = 0 THEN 'Out of Stock'
                       WHEN p.stock_qty <= p.reorder_level THEN 'Low Stock'
                       ELSE 'Healthy'
                   END AS stock_status
            FROM products p
            JOIN categories c ON p.category_id = c.category_id
            JOIN suppliers s ON p.preferred_supplier_id = s.supplier_id
            ORDER BY (p.stock_qty <= p.reorder_level) DESC, c.category_name, p.product_name
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def adjust_stock(user: Dict[str, Any], payload: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("storekeeper", "manager", "director"))
    product_id = int(payload.get("product_id", 0))
    qty_change = int(payload.get("qty_change", 0))
    movement_type = payload.get("movement_type", "Adjustment")
    remarks = str(payload.get("remarks", "")).strip() or "Manual yard stock audit adjustment"
    if movement_type not in ("Adjustment", "Damage/Offcut"):
        raise ServiceError("Movement type must be 'Adjustment' or 'Damage/Offcut'.")
    if qty_change == 0:
        raise ServiceError("Quantity change cannot be zero.")

    conn = get_connection(db_path)
    try:
        prod = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
        if not prod:
            raise ServiceError("Product not found.", status_code=404)
        new_qty = prod["stock_qty"] + qty_change
        if new_qty < 0:
            raise ServiceError(f"Adjustment would result in negative stock ({new_qty}) for {prod['product_name']}.")

        conn.execute("UPDATE products SET stock_qty = ? WHERE product_id = ?", (new_qty, product_id))
        ref_doc = f"ADJ-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        conn.execute(
            """INSERT INTO stock_movements (product_id, user_id, movement_type, qty_change, reference_doc, movement_date, remarks)
               VALUES (?,?,?,?,?,?,?)""",
            (product_id, user["user_id"], movement_type, qty_change, ref_doc, _now_str(), remarks),
        )
        _log_audit(conn, user["user_id"], "STOCK_ADJUSTMENT", "PRODUCTS", product_id,
                   f"{prod['sku']} adjusted by {qty_change:+d} (new stock: {new_qty}) - {remarks}")
        conn.commit()
        return {"product_id": product_id, "sku": prod["sku"], "new_stock_qty": new_qty, "reference_doc": ref_doc}
    finally:
        conn.close()


def list_stock_movements(limit: int = 40, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT m.*, p.sku, p.product_name, u.full_name AS staff_name
            FROM stock_movements m
            JOIN products p ON m.product_id = p.product_id
            JOIN users u ON m.user_id = u.user_id
            ORDER BY m.movement_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sales, Proforma Quotes, Credit Enforcement & Yard Dispatch
# ---------------------------------------------------------------------------
def create_sale_or_quote(user: Dict[str, Any], payload: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("sales_clerk", "manager", "director", "contractor"))
    customer_id = int(payload.get("customer_id", 0))
    if user["role"] == "contractor":
        customer_id = user.get("customer_id") or customer_id
        sale_type = "Proforma"
        payment_method = "Quote"
    else:
        sale_type = payload.get("sale_type", "Sale")
        payment_method = payload.get("payment_method", "Cash")

    if sale_type not in ("Sale", "Proforma"):
        raise ServiceError("sale_type must be 'Sale' or 'Proforma'.")
    if payment_method not in ("Cash", "MTN MoMo", "Airtel Money", "Bank Transfer", "Credit", "Quote"):
        raise ServiceError("Invalid payment method.")

    items_in = payload.get("items") or []
    if not items_in:
        raise ServiceError("Order must contain at least one line item.")

    amount_paid_input = float(payload.get("amount_paid_ugx", 0) or 0)
    manager_override = bool(payload.get("manager_override", False))
    notes = str(payload.get("notes", "")).strip()

    conn = get_connection(db_path)
    try:
        cust = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
        if not cust:
            raise ServiceError("Selected customer was not found.", status_code=404)

        if sale_type == "Sale" and payment_method == "Credit" and cust["customer_type"] == "Walk-in":
            raise ServiceError("Walk-in cash customers are not eligible for credit sales. Choose a registered contractor or cash/MoMo.")

        # Validate & price line items
        aggregated: Dict[int, int] = {}
        for item in items_in:
            pid = int(item.get("product_id", 0))
            qty = int(item.get("quantity", 0))
            if qty <= 0:
                raise ServiceError("Item quantity must be greater than zero.")
            aggregated[pid] = aggregated.get(pid, 0) + qty

        resolved_items = []
        total_ugx = 0.0
        for pid, qty in aggregated.items():
            prod = conn.execute("SELECT * FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not prod:
                raise ServiceError(f"Product ID {pid} not found.", status_code=404)
            if sale_type == "Sale" and prod["stock_qty"] < qty:
                raise ServiceError(
                    f"Insufficient stock for {prod['product_name']} ({prod['sku']}): requested {qty}, available {prod['stock_qty']}.",
                    status_code=400,
                    details={"sku": prod["sku"], "requested": qty, "available": prod["stock_qty"]},
                )
            line_total = round(prod["selling_price_ugx"] * qty, 2)
            total_ugx += line_total
            resolved_items.append({"prod": dict(prod), "qty": qty, "line_total": line_total})

        subtotal_ugx = round(total_ugx / 1.18, 2)
        vat_ugx = round(total_ugx - subtotal_ugx, 2)

        # Determine paid amount & credit balance impact
        if sale_type == "Proforma":
            payment_status = "Quote"
            paid_ugx = 0.0
            dispatch_status = "Pending"
        elif payment_method in ("Cash", "MTN MoMo", "Airtel Money", "Bank Transfer"):
            paid_ugx = total_ugx
            payment_status = "Paid"
            dispatch_status = "Collected" if cust["customer_type"] == "Walk-in" else "Pending"
        else:  # Credit / Partial Credit
            paid_ugx = max(0.0, min(amount_paid_input, total_ugx))
            credit_added = total_ugx - paid_ugx
            projected_balance = cust["current_balance_ugx"] + credit_added
            if projected_balance > cust["credit_limit_ugx"]:
                if not (manager_override and user["role"] in ("manager", "director")):
                    headroom = max(0.0, cust["credit_limit_ugx"] - cust["current_balance_ugx"])
                    raise ServiceError(
                        f"Credit limit exceeded for {cust['customer_name']}. Remaining credit headroom is UGX {headroom:,.0f}; order needs UGX {credit_added:,.0f}.",
                        status_code=400,
                        details={
                            "credit_limit_ugx": cust["credit_limit_ugx"],
                            "current_balance_ugx": cust["current_balance_ugx"],
                            "headroom_ugx": headroom,
                            "required_credit_ugx": credit_added,
                        },
                    )
            payment_status = "Paid" if paid_ugx >= total_ugx else ("Partial" if paid_ugx > 0 else "Credit")
            dispatch_status = "Pending"

        # Generate sequential invoice/quote number
        prefix = "QT" if sale_type == "Proforma" else "INV"
        cnt = conn.execute("SELECT COUNT(*) FROM sales_orders").fetchone()[0] + 1
        inv_no = f"{prefix}-2026-{1200 + cnt}"
        now_s = _now_str()
        due_dt = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        cur = conn.execute(
            """INSERT INTO sales_orders (customer_id, user_id, invoice_number, sale_date, due_date, sale_type,
               payment_method, payment_status, subtotal_ugx, vat_ugx, total_ugx, amount_paid_ugx, dispatch_status, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (customer_id, user["user_id"], inv_no, now_s, due_dt, sale_type, payment_method,
             payment_status, subtotal_ugx, vat_ugx, total_ugx, paid_ugx, dispatch_status, notes),
        )
        sale_id = cur.lastrowid

        low_stock_alerts = []
        for entry in resolved_items:
            p = entry["prod"]
            qty = entry["qty"]
            conn.execute(
                """INSERT INTO sale_items (sale_id, product_id, quantity, unit_price_ugx, unit_cost_ugx, line_total_ugx)
                   VALUES (?,?,?,?,?,?)""",
                (sale_id, p["product_id"], qty, p["selling_price_ugx"], p["unit_cost_ugx"], entry["line_total"]),
            )
            if sale_type == "Sale":
                new_stock = p["stock_qty"] - qty
                conn.execute("UPDATE products SET stock_qty = ? WHERE product_id = ?", (new_stock, p["product_id"]))
                conn.execute(
                    """INSERT INTO stock_movements (product_id, user_id, movement_type, qty_change, reference_doc, movement_date, remarks)
                       VALUES (?,?,?,?,?,?,?)""",
                    (p["product_id"], user["user_id"], "Sale Out", -qty, inv_no, now_s, f"Sold to {cust['customer_name']}"),
                )
                if new_stock <= p["reorder_level"]:
                    low_stock_alerts.append({"sku": p["sku"], "product_name": p["product_name"], "stock_qty": new_stock, "reorder_level": p["reorder_level"]})

        if sale_type == "Sale":
            if paid_ugx > 0:
                pay_m = payment_method if payment_method != "Credit" else str(payload.get("deposit_method", "Cash"))
                if pay_m not in ("Cash", "MTN MoMo", "Airtel Money", "Bank Transfer"):
                    pay_m = "Cash"
                conn.execute(
                    """INSERT INTO payments (sale_id, customer_id, received_by, payment_date, amount_ugx, method, reference_code)
                       VALUES (?,?,?,?,?,?,?)""",
                    (sale_id, customer_id, user["user_id"], now_s, paid_ugx, pay_m, f"PAY-{inv_no}"),
                )
            credit_added = total_ugx - paid_ugx
            if credit_added > 0:
                conn.execute("UPDATE customers SET current_balance_ugx = current_balance_ugx + ? WHERE customer_id = ?", (credit_added, customer_id))

        action_name = "CREATE_PROFORMA" if sale_type == "Proforma" else "CREATE_SALE"
        if manager_override and sale_type == "Sale":
            action_name = "CREATE_SALE_CREDIT_OVERRIDE"
        _log_audit(conn, user["user_id"], action_name, "SALES_ORDERS", sale_id,
                   f"{inv_no} ({payment_status}) for {cust['customer_name']} totaling UGX {total_ugx:,.0f}")
        conn.commit()
        return {
            "sale_id": sale_id,
            "invoice_number": inv_no,
            "sale_type": sale_type,
            "payment_status": payment_status,
            "total_ugx": total_ugx,
            "amount_paid_ugx": paid_ugx,
            "low_stock_alerts": low_stock_alerts,
        }
    finally:
        conn.close()


def list_sales(user: Dict[str, Any], db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        where_clause = ""
        params: Tuple[Any, ...] = ()
        if user["role"] == "contractor" and user.get("customer_id"):
            where_clause = "WHERE s.customer_id = ?"
            params = (user["customer_id"],)

        rows = conn.execute(
            f"""
            SELECT s.*, c.customer_name, c.customer_type, c.location, u.full_name AS clerk_name
            FROM sales_orders s
            JOIN customers c ON s.customer_id = c.customer_id
            JOIN users u ON s.user_id = u.user_id
            {where_clause}
            ORDER BY s.sale_date DESC, s.sale_id DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_sale_detail(sale_id: int, user: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        order = conn.execute(
            """
            SELECT s.*, c.customer_name, c.customer_type, c.phone AS customer_phone,
                   c.location AS customer_location, u.full_name AS clerk_name
            FROM sales_orders s
            JOIN customers c ON s.customer_id = c.customer_id
            JOIN users u ON s.user_id = u.user_id
            WHERE s.sale_id = ?
            """,
            (sale_id,),
        ).fetchone()
        if not order:
            raise ServiceError("Invoice/Quote not found.", status_code=404)
        if user["role"] == "contractor" and order["customer_id"] != user.get("customer_id"):
            raise ServiceError("You can only view your own contractor orders.", status_code=403)

        items = conn.execute(
            """
            SELECT si.*, p.sku, p.product_name, p.unit_of_measure, p.yard_location
            FROM sale_items si
            JOIN products p ON si.product_id = p.product_id
            WHERE si.sale_id = ?
            """,
            (sale_id,),
        ).fetchall()
        out = dict(order)
        out["items"] = [dict(i) for i in items]
        return out
    finally:
        conn.close()


def mark_dispatched(user: Dict[str, Any], sale_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("storekeeper", "manager", "director"))
    conn = get_connection(db_path)
    try:
        order = conn.execute("SELECT * FROM sales_orders WHERE sale_id = ?", (sale_id,)).fetchone()
        if not order:
            raise ServiceError("Order not found.", status_code=404)
        if order["sale_type"] != "Sale":
            raise ServiceError("Proforma quotes cannot be dispatched until converted to a confirmed sale.")
        conn.execute("UPDATE sales_orders SET dispatch_status = 'Dispatched' WHERE sale_id = ?", (sale_id,))
        _log_audit(conn, user["user_id"], "DISPATCH_ORDER", "SALES_ORDERS", sale_id, f"Yard dispatched {order['invoice_number']}")
        conn.commit()
        return {"sale_id": sale_id, "invoice_number": order["invoice_number"], "dispatch_status": "Dispatched"}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Customers & Credit Repayments
# ---------------------------------------------------------------------------
def list_customers(user: Dict[str, Any], db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        where_clause = ""
        params: Tuple[Any, ...] = ()
        if user["role"] == "contractor" and user.get("customer_id"):
            where_clause = "WHERE customer_id = ?"
            params = (user["customer_id"],)
        rows = conn.execute(
            f"""
            SELECT *,
                   CASE WHEN credit_limit_ugx > 0 THEN ROUND((current_balance_ugx / credit_limit_ugx) * 100, 1) ELSE 0 END AS utilization_pct,
                   MAX(0, credit_limit_ugx - current_balance_ugx) AS available_headroom_ugx
            FROM customers
            {where_clause}
            ORDER BY customer_id
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def record_payment(user: Dict[str, Any], payload: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("sales_clerk", "manager", "director"))
    sale_id = int(payload.get("sale_id", 0))
    amount = float(payload.get("amount_ugx", 0) or 0)
    method = payload.get("method", "MTN MoMo")
    reference_code = str(payload.get("reference_code", "")).strip() or f"MOMO-{datetime.now().strftime('%H%M%S')}"
    if amount <= 0:
        raise ServiceError("Payment amount must be greater than zero.")
    if method not in ("Cash", "MTN MoMo", "Airtel Money", "Bank Transfer"):
        raise ServiceError("Invalid payment method.")

    conn = get_connection(db_path)
    try:
        order = conn.execute("SELECT * FROM sales_orders WHERE sale_id = ?", (sale_id,)).fetchone()
        if not order:
            raise ServiceError("Invoice not found.", status_code=404)
        if order["sale_type"] != "Sale":
            raise ServiceError("Payments can only be applied to confirmed invoices, not proforma quotes.")
        outstanding = round(order["total_ugx"] - order["amount_paid_ugx"], 2)
        if outstanding <= 0:
            raise ServiceError(f"Invoice {order['invoice_number']} is already fully paid.")
        applied = min(amount, outstanding)
        new_paid = round(order["amount_paid_ugx"] + applied, 2)
        new_status = "Paid" if new_paid >= order["total_ugx"] - 0.5 else "Partial"

        conn.execute("UPDATE sales_orders SET amount_paid_ugx = ?, payment_status = ? WHERE sale_id = ?", (new_paid, new_status, sale_id))
        conn.execute("UPDATE customers SET current_balance_ugx = MAX(0, current_balance_ugx - ?) WHERE customer_id = ?", (applied, order["customer_id"]))
        conn.execute(
            """INSERT INTO payments (sale_id, customer_id, received_by, payment_date, amount_ugx, method, reference_code)
               VALUES (?,?,?,?,?,?,?)""",
            (sale_id, order["customer_id"], user["user_id"], _now_str(), applied, method, reference_code),
        )
        _log_audit(conn, user["user_id"], "RECORD_PAYMENT", "PAYMENTS", sale_id,
                   f"Received UGX {applied:,.0f} ({method}, {reference_code}) on {order['invoice_number']}")
        conn.commit()
        return {"sale_id": sale_id, "invoice_number": order["invoice_number"], "applied_ugx": applied, "new_status": new_status}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Procurement & Goods Received Notes (GRN)
# ---------------------------------------------------------------------------
def list_suppliers(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM suppliers ORDER BY supplier_name").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_purchase_orders(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        pos = conn.execute(
            """
            SELECT po.*, s.supplier_name, s.lead_time_days, u.full_name AS created_by_name
            FROM purchase_orders po
            JOIN suppliers s ON po.supplier_id = s.supplier_id
            JOIN users u ON po.created_by = u.user_id
            ORDER BY po.po_id DESC
            """
        ).fetchall()
        result = []
        for po in pos:
            d = dict(po)
            items = conn.execute(
                """
                SELECT pi.*, p.sku, p.product_name, p.unit_of_measure
                FROM purchase_items pi
                JOIN products p ON pi.product_id = p.product_id
                WHERE pi.po_id = ?
                """,
                (po["po_id"],),
            ).fetchall()
            d["items"] = [dict(i) for i in items]
            result.append(d)
        return result
    finally:
        conn.close()


def create_purchase_order(user: Dict[str, Any], payload: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("manager", "director"))
    supplier_id = int(payload.get("supplier_id", 0))
    items_in = payload.get("items") or []
    notes = str(payload.get("notes", "")).strip()
    auto_approve = bool(payload.get("approve_immediately", False))
    if not items_in:
        raise ServiceError("Purchase Order must include at least one item.")

    conn = get_connection(db_path)
    try:
        sup = conn.execute("SELECT * FROM suppliers WHERE supplier_id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise ServiceError("Supplier not found.", status_code=404)

        total_cost = 0.0
        resolved = []
        for it in items_in:
            pid = int(it.get("product_id", 0))
            qty = int(it.get("qty_ordered", 0))
            if qty <= 0:
                raise ServiceError("Ordered quantity must be positive.")
            prod = conn.execute("SELECT * FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not prod:
                raise ServiceError(f"Product {pid} not found.", status_code=404)
            ucost = float(it.get("unit_cost_ugx") or prod["unit_cost_ugx"])
            lcost = round(ucost * qty, 2)
            total_cost += lcost
            resolved.append((pid, qty, ucost, lcost))

        cnt = conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0] + 1
        po_no = f"PO-2026-{40 + cnt:03d}"
        status = "Approved" if auto_approve else "Draft"
        expected = (datetime.now() + timedelta(days=sup["lead_time_days"])).strftime("%Y-%m-%d")

        cur = conn.execute(
            """INSERT INTO purchase_orders (supplier_id, created_by, po_number, order_date, expected_date, status, total_cost_ugx, notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (supplier_id, user["user_id"], po_no, _today_str(), expected, status, total_cost, notes),
        )
        po_id = cur.lastrowid
        for pid, qty, ucost, lcost in resolved:
            conn.execute(
                "INSERT INTO purchase_items (po_id, product_id, qty_ordered, qty_received, unit_cost_ugx, line_cost_ugx) VALUES (?,?,?,?,?,?)",
                (po_id, pid, qty, 0, ucost, lcost),
            )
        _log_audit(conn, user["user_id"], "CREATE_PO", "PURCHASE_ORDERS", po_id,
                   f"Created {po_no} ({status}) with {sup['supplier_name']} totaling UGX {total_cost:,.0f}")
        conn.commit()
        return {"po_id": po_id, "po_number": po_no, "status": status, "total_cost_ugx": total_cost}
    finally:
        conn.close()


def approve_purchase_order(user: Dict[str, Any], po_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("manager", "director"))
    conn = get_connection(db_path)
    try:
        po = conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
        if not po:
            raise ServiceError("Purchase Order not found.", status_code=404)
        if po["status"] != "Draft":
            raise ServiceError(f"Only Draft POs can be approved (current status: {po['status']}).")
        conn.execute("UPDATE purchase_orders SET status = 'Approved' WHERE po_id = ?", (po_id,))
        _log_audit(conn, user["user_id"], "APPROVE_PO", "PURCHASE_ORDERS", po_id, f"Approved {po['po_number']}")
        conn.commit()
        return {"po_id": po_id, "po_number": po["po_number"], "status": "Approved"}
    finally:
        conn.close()


def receive_purchase_order(user: Dict[str, Any], po_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    require_roles(user, ("storekeeper", "manager", "director"))
    conn = get_connection(db_path)
    try:
        po = conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
        if not po:
            raise ServiceError("Purchase Order not found.", status_code=404)
        if po["status"] != "Approved":
            raise ServiceError(f"Only Approved POs can be received via GRN (current status: {po['status']}).")

        items = conn.execute("SELECT * FROM purchase_items WHERE po_id = ?", (po_id,)).fetchall()
        now_s = _now_str()
        for it in items:
            conn.execute("UPDATE purchase_items SET qty_received = qty_ordered WHERE po_item_id = ?", (it["po_item_id"],))
            conn.execute("UPDATE products SET stock_qty = stock_qty + ? WHERE product_id = ?", (it["qty_ordered"], it["product_id"]))
            conn.execute(
                """INSERT INTO stock_movements (product_id, user_id, movement_type, qty_change, reference_doc, movement_date, remarks)
                   VALUES (?,?,?,?,?,?,?)""",
                (it["product_id"], user["user_id"], "PO Receipt", it["qty_ordered"], po["po_number"], now_s, f"GRN receipt for {po['po_number']}"),
            )
        conn.execute("UPDATE purchase_orders SET status = 'Received', received_date = ? WHERE po_id = ?", (_today_str(), po_id))
        _log_audit(conn, user["user_id"], "RECEIVE_GRN", "PURCHASE_ORDERS", po_id, f"Received GRN for {po['po_number']} into yard stock")
        conn.commit()
        return {"po_id": po_id, "po_number": po["po_number"], "status": "Received"}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# MIS Multi-Level Decision Support (Operational, Tactical, Strategic)
# ---------------------------------------------------------------------------
def get_mis_analytics(user: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        # Operational summary
        op = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM products WHERE stock_qty <= reorder_level) AS low_stock_count,
                (SELECT COUNT(*) FROM sales_orders WHERE sale_type = 'Sale' AND dispatch_status = 'Pending') AS pending_dispatch_count,
                (SELECT COUNT(*) FROM purchase_orders WHERE status = 'Approved') AS awaiting_grn_count,
                (SELECT COALESCE(SUM(total_ugx), 0) FROM sales_orders WHERE sale_type = 'Sale') AS total_revenue_ugx,
                (SELECT COALESCE(SUM(vat_ugx), 0) FROM sales_orders WHERE sale_type = 'Sale') AS total_vat_ugx,
                (SELECT COALESCE(SUM(current_balance_ugx), 0) FROM customers) AS total_receivables_ugx,
                (SELECT COALESCE(SUM(stock_qty * unit_cost_ugx), 0) FROM products) AS inventory_valuation_ugx
            """
        ).fetchone()

        # Tactical Decision 1: Reorder Recommendations
        reorder_rows = conn.execute(
            """
            SELECT p.product_id, p.sku, p.product_name, p.stock_qty, p.reorder_level, p.unit_cost_ugx,
                   p.preferred_supplier_id, s.supplier_name, s.lead_time_days,
                   MAX(p.reorder_level * 2 - p.stock_qty, p.reorder_level) AS suggested_order_qty,
                   MAX(p.reorder_level * 2 - p.stock_qty, p.reorder_level) * p.unit_cost_ugx AS estimated_po_cost_ugx
            FROM products p
            JOIN suppliers s ON p.preferred_supplier_id = s.supplier_id
            WHERE p.stock_qty <= p.reorder_level
            ORDER BY (p.stock_qty * 1.0 / MAX(p.reorder_level, 1)) ASC
            """
        ).fetchall()

        # Tactical Decision 2: Aged Contractor Receivables
        debtors_rows = conn.execute(
            """
            SELECT c.customer_id, c.customer_name, c.location, c.phone, c.credit_limit_ugx, c.current_balance_ugx,
                   ROUND((c.current_balance_ugx / NULLIF(c.credit_limit_ugx, 0)) * 100, 1) AS utilization_pct,
                   MIN(CASE WHEN s.sale_type='Sale' AND s.payment_status IN ('Credit','Partial') THEN s.sale_date END) AS oldest_unpaid_date
            FROM customers c
            LEFT JOIN sales_orders s ON c.customer_id = s.customer_id
            WHERE c.current_balance_ugx > 0
            GROUP BY c.customer_id
            ORDER BY c.current_balance_ugx DESC
            """
        ).fetchall()
        now = datetime.now()
        aged_debtors = []
        for r in debtors_rows:
            d = dict(r)
            days_old = 0
            if d["oldest_unpaid_date"]:
                try:
                    dt = datetime.strptime(d["oldest_unpaid_date"][:10], "%Y-%m-%d")
                    days_old = max(0, (now - dt).days)
                except ValueError:
                    days_old = 0
            d["oldest_age_days"] = days_old
            d["aging_bucket"] = "61+ Days (High Risk)" if days_old > 60 else ("31-60 Days (Follow-up)" if days_old > 30 else "0-30 Days (Current)")
            aged_debtors.append(d)

        # Strategic Decision 1 & 2: Category Profitability & Margin Mix
        cat_rows = conn.execute(
            """
            SELECT c.category_name,
                   COALESCE(SUM(si.line_total_ugx), 0) AS revenue_ugx,
                   COALESCE(SUM(si.quantity * si.unit_cost_ugx), 0) AS cogs_ugx,
                   COALESCE(SUM(si.line_total_ugx - (si.quantity * si.unit_cost_ugx)), 0) AS gross_profit_ugx,
                   COALESCE(SUM(si.quantity), 0) AS units_sold
            FROM categories c
            LEFT JOIN products p ON c.category_id = p.category_id
            LEFT JOIN sale_items si ON p.product_id = si.product_id
            LEFT JOIN sales_orders so ON si.sale_id = so.sale_id AND so.sale_type = 'Sale'
            GROUP BY c.category_id
            ORDER BY gross_profit_ugx DESC
            """
        ).fetchall()
        category_mix = []
        for r in cat_rows:
            d = dict(r)
            rev = d["revenue_ugx"] or 0
            d["margin_pct"] = round((d["gross_profit_ugx"] / rev) * 100, 1) if rev > 0 else 0.0
            category_mix.append(d)

        # Monthly Revenue & Cash vs Credit Trend
        monthly_rows = conn.execute(
            """
            SELECT strftime('%Y-%m', sale_date) AS month,
                   ROUND(SUM(total_ugx), 2) AS revenue_ugx,
                   ROUND(SUM(amount_paid_ugx), 2) AS cash_collected_ugx,
                   ROUND(SUM(total_ugx - amount_paid_ugx), 2) AS credit_extended_ugx,
                   COUNT(*) AS order_count
            FROM sales_orders
            WHERE sale_type = 'Sale'
            GROUP BY strftime('%Y-%m', sale_date)
            ORDER BY month ASC
            """
        ).fetchall()

        # Regional Demand Concentration (Strategic Satellite Yard Decision)
        region_rows = conn.execute(
            """
            SELECT c.location,
                   COUNT(DISTINCT s.sale_id) AS orders_count,
                   ROUND(COALESCE(SUM(s.total_ugx), 0), 2) AS total_sales_ugx
            FROM customers c
            JOIN sales_orders s ON c.customer_id = s.customer_id AND s.sale_type = 'Sale'
            GROUP BY c.location
            ORDER BY total_sales_ugx DESC
            """
        ).fetchall()

        return {
            "operational": dict(op),
            "tactical": {
                "reorder_recommendations": [dict(r) for r in reorder_rows],
                "aged_debtors": aged_debtors,
            },
            "strategic": {
                "category_mix": category_mix,
                "monthly_trend": [dict(r) for r in monthly_rows],
                "regional_demand": [dict(r) for r in region_rows],
            },
        }
    finally:
        conn.close()


def list_audit_logs(user: Dict[str, Any], limit: int = 50, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    require_roles(user, ("manager", "director"))
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT a.*, COALESCE(u.full_name, 'System') AS user_name, COALESCE(u.role, 'system') AS role
            FROM audit_logs a
            LEFT JOIN users u ON a.user_id = u.user_id
            ORDER BY a.log_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def export_ura_vat_csv(user: Dict[str, Any], db_path: str = DB_PATH) -> str:
    require_roles(user, ("manager", "director", "sales_clerk"))
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT s.invoice_number, s.sale_date, c.customer_name, s.payment_method, s.payment_status,
                   s.subtotal_ugx, s.vat_ugx, s.total_ugx, s.amount_paid_ugx
            FROM sales_orders s
            JOIN customers c ON s.customer_id = c.customer_id
            WHERE s.sale_type = 'Sale'
            ORDER BY s.sale_date DESC
            """
        ).fetchall()
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Invoice Number", "Sale Date", "Customer", "Payment Method", "Status",
                         "Taxable Subtotal (UGX)", "Output VAT 18% (UGX)", "Gross Total (UGX)", "Amount Paid (UGX)"])
        for r in rows:
            writer.writerow([r["invoice_number"], r["sale_date"], r["customer_name"], r["payment_method"],
                             r["payment_status"], f"{r['subtotal_ugx']:.2f}", f"{r['vat_ugx']:.2f}",
                             f"{r['total_ugx']:.2f}", f"{r['amount_paid_ugx']:.2f}"])
        _log_audit(conn, user["user_id"], "EXPORT_URA_VAT", "SALES_ORDERS", None, "Exported URA Output VAT CSV report")
        conn.commit()
        return buf.getvalue()
    finally:
        conn.close()
