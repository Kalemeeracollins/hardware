"""
End-to-End Integration & Functional Test Suite for KBHTS MIS Prototype.
Verifies authentication, RBAC, ACID stock & credit guards, GRN receiving,
repayments, tactical/strategic MIS analytics, and URA VAT CSV export.
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from backend.database import init_db
from backend.server import create_server


class TestKBHTSMIS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        init_db(cls.tmp.name, force_reseed=True)
        cls.server = create_server(host="127.0.0.1", port=0, db_path=cls.tmp.name)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if os.path.exists(cls.tmp.name):
            os.remove(cls.tmp.name)

    def _req(self, method, path, body=None, token=None):
        headers = {}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ctype else raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw)

    def _login(self, username, password):
        st, data = self._req("POST", "/api/auth/login", {"username": username, "password": password})
        self.assertEqual(st, 200)
        return data["token"], data["user"]

    def test_01_auth_and_rbac(self):
        st, _ = self._req("POST", "/api/auth/login", {"username": "director", "password": "wrong"})
        self.assertEqual(st, 401)
        sales_tok, _ = self._login("sales", "Sales@2026")
        st, _ = self._req("GET", "/api/audit-logs", token=sales_tok)
        self.assertEqual(st, 403)
        dir_tok, _ = self._login("director", "Director@2026")
        st, logs = self._req("GET", "/api/audit-logs", token=dir_tok)
        self.assertEqual(st, 200)
        self.assertGreater(len(logs["logs"]), 0)

    def test_02_pos_cash_sale_deducts_stock_and_logs(self):
        sales_tok, _ = self._login("sales", "Sales@2026")
        _, prods = self._req("GET", "/api/products", token=sales_tok)
        cypress = next(p for p in prods["products"] if p["sku"] == "TMB-CYP-4X2")
        before_qty = cypress["stock_qty"]

        st, res = self._req("POST", "/api/sales", {
            "customer_id": 1,
            "sale_type": "Sale",
            "payment_method": "MTN MoMo",
            "items": [{"product_id": cypress["product_id"], "quantity": 10}],
        }, token=sales_tok)
        self.assertEqual(st, 201)
        self.assertEqual(res["payment_status"], "Paid")

        _, prods_after = self._req("GET", "/api/products", token=sales_tok)
        cypress_after = next(p for p in prods_after["products"] if p["sku"] == "TMB-CYP-4X2")
        self.assertEqual(cypress_after["stock_qty"], before_qty - 10)

    def test_03_stockout_and_credit_limit_guards(self):
        sales_tok, _ = self._login("sales", "Sales@2026")
        _, prods = self._req("GET", "/api/products", token=sales_tok)
        tank = next(p for p in prods["products"] if p["sku"] == "PLM-TNK-5KL")

        # Stockout check
        st, err = self._req("POST", "/api/sales", {
            "customer_id": 1, "sale_type": "Sale", "payment_method": "Cash",
            "items": [{"product_id": tank["product_id"], "quantity": tank["stock_qty"] + 50}],
        }, token=sales_tok)
        self.assertEqual(st, 400)
        self.assertIn("Insufficient stock", err["error"])

        # Credit limit check on Lubaga Timber (limit 10M, already carries high seeded balance)
        cypress = next(p for p in prods["products"] if p["sku"] == "TMB-CYP-4X2")
        st, err = self._req("POST", "/api/sales", {
            "customer_id": 6, "sale_type": "Sale", "payment_method": "Credit",
            "items": [{"product_id": cypress["product_id"], "quantity": 500}] if cypress["stock_qty"] >= 500 else [{"product_id": cypress["product_id"], "quantity": 150}],
        }, token=sales_tok)
        # Ensure we trigger credit guard even with moderate qty if balance + order > 10M
        if st == 201:
            st, err = self._req("POST", "/api/sales", {
                "customer_id": 6, "sale_type": "Sale", "payment_method": "Credit",
                "items": [{"product_id": tank["product_id"], "quantity": 5}],
            }, token=sales_tok)
        self.assertEqual(st, 400)

    def test_04_procurement_and_grn_receiving(self):
        mgr_tok, _ = self._login("manager", "Manager@2026")
        store_tok, _ = self._login("store", "Store@2026")
        _, prods = self._req("GET", "/api/products", token=mgr_tok)
        hima = next(p for p in prods["products"] if p["sku"] == "CEM-HIM-32N")
        before_stock = hima["stock_qty"]

        st, po = self._req("POST", "/api/purchase-orders", {
            "supplier_id": hima["preferred_supplier_id"],
            "approve_immediately": True,
            "items": [{"product_id": hima["product_id"], "qty_ordered": 50}],
        }, token=mgr_tok)
        self.assertEqual(st, 201)

        # Storekeeper receives GRN
        st2, rec = self._req("POST", f"/api/purchase-orders/{po['po_id']}/receive", {}, token=store_tok)
        self.assertEqual(st2, 200)
        self.assertEqual(rec["status"], "Received")

        _, prods2 = self._req("GET", "/api/products", token=store_tok)
        hima2 = next(p for p in prods2["products"] if p["sku"] == "CEM-HIM-32N")
        self.assertEqual(hima2["stock_qty"], before_stock + 50)

    def test_05_analytics_and_ura_csv(self):
        dir_tok, _ = self._login("director", "Director@2026")
        st, an = self._req("GET", "/api/analytics", token=dir_tok)
        self.assertEqual(st, 200)
        self.assertIn("operational", an)
        self.assertIn("tactical", an)
        self.assertIn("strategic", an)
        self.assertGreater(len(an["strategic"]["category_mix"]), 0)

        st_csv, csv_body = self._req("GET", "/api/reports/ura-vat.csv", token=dir_tok)
        self.assertEqual(st_csv, 200)
        self.assertIn("Output VAT 18%", csv_body)

    def test_06_contractor_portal_and_repayment(self):
        con_tok, con_user = self._login("contractor", "Client@2026")
        st, sales = self._req("GET", "/api/sales", token=con_tok)
        self.assertEqual(st, 200)
        # Contractor only sees own orders
        for s in sales["sales"]:
            self.assertEqual(s["customer_id"], con_user["customer_id"])

        # Submit Proforma quote
        _, prods = self._req("GET", "/api/products", token=con_tok)
        cem = next(p for p in prods["products"] if p["sku"] == "CEM-TOR-42N")
        before_stock = cem["stock_qty"]
        st_q, qt = self._req("POST", "/api/sales", {
            "items": [{"product_id": cem["product_id"], "quantity": 15}],
            "notes": "Wakiso site quotation",
        }, token=con_tok)
        self.assertEqual(st_q, 201)
        self.assertEqual(qt["sale_type"], "Proforma")
        self.assertEqual(qt["payment_status"], "Quote")

        # Proforma must NOT deduct stock
        _, prods2 = self._req("GET", "/api/products", token=con_tok)
        cem2 = next(p for p in prods2["products"] if p["sku"] == "CEM-TOR-42N")
        self.assertEqual(cem2["stock_qty"], before_stock)

        # Record repayment on an unpaid invoice as sales clerk
        sales_tok, _ = self._login("sales", "Sales@2026")
        _, all_sales = self._req("GET", "/api/sales", token=sales_tok)
        open_inv = next(s for s in all_sales["sales"] if s["sale_type"] == "Sale" and s["payment_status"] in ("Credit", "Partial"))
        st_p, pay = self._req("POST", "/api/payments", {
            "sale_id": open_inv["sale_id"],
            "amount_ugx": 200000,
            "method": "MTN MoMo",
            "reference_code": "MOMO-TEST-991",
        }, token=sales_tok)
        self.assertEqual(st_p, 201)
        self.assertEqual(pay["applied_ugx"], 200000)

    def test_07_yard_dispatch_and_stock_adjustment(self):
        store_tok, _ = self._login("store", "Store@2026")
        _, sales = self._req("GET", "/api/sales", token=store_tok)
        pending = next(s for s in sales["sales"] if s["sale_type"] == "Sale" and s["dispatch_status"] == "Pending")
        st_d, disp = self._req("POST", f"/api/sales/{pending['sale_id']}/dispatch", {}, token=store_tok)
        self.assertEqual(st_d, 200)
        self.assertEqual(disp["dispatch_status"], "Dispatched")

        _, prods = self._req("GET", "/api/products", token=store_tok)
        pine = next(p for p in prods["products"] if p["sku"] == "TMB-PIN-6X1")
        st_a, adj = self._req("POST", "/api/stock/adjust", {
            "product_id": pine["product_id"],
            "movement_type": "Damage/Offcut",
            "qty_change": -2,
            "remarks": "Split timber end offcuts",
        }, token=store_tok)
        self.assertEqual(st_a, 200)
        self.assertEqual(adj["new_stock_qty"], pine["stock_qty"] - 2)


if __name__ == "__main__":
    unittest.main()
