"""
REST API Controller & Static Web Server (Tier 2) for KBHTS MIS.
Serves the single-page web application (frontend/) and exposes JSON REST endpoints
under /api/* backed by the Application Service Layer (services.py).
"""
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from backend import services
from backend.database import DB_PATH, init_db

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


class MISRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler dispatching REST API routes and static frontend assets."""

    db_path = DB_PATH

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy console access logs during tests unless needed
        pass

    def _send_json(self, status: int, data: Any) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, filename: str, csv_text: str) -> None:
        body = csv_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise services.ServiceError(f"Malformed JSON payload: {exc}", status_code=400)

    def _token(self) -> Optional[str]:
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:].strip()
        return self.headers.get("X-Auth-Token")

    def _handle_api_error(self, exc: Exception) -> None:
        if isinstance(exc, services.ServiceError):
            self._send_json(exc.status_code, {"error": exc.message, "details": exc.details})
        elif isinstance(exc, (ValueError, KeyError)):
            self._send_json(400, {"error": str(exc)})
        else:
            self._send_json(500, {"error": f"Internal server error: {exc}"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(200, {"status": "ok", "system": "KBHTS MIS Prototype"})
            return

        if path.startswith("/api/"):
            try:
                user = services.get_session_user(self._token())
                if path == "/api/me":
                    self._send_json(200, {"user": user})
                elif path == "/api/products":
                    self._send_json(200, {"products": services.list_products(self.db_path)})
                elif path == "/api/stock-movements":
                    self._send_json(200, {"movements": services.list_stock_movements(db_path=self.db_path)})
                elif path == "/api/customers":
                    self._send_json(200, {"customers": services.list_customers(user, self.db_path)})
                elif path == "/api/suppliers":
                    self._send_json(200, {"suppliers": services.list_suppliers(self.db_path)})
                elif path == "/api/sales":
                    self._send_json(200, {"sales": services.list_sales(user, self.db_path)})
                elif path.startswith("/api/sales/"):
                    sale_id = int(path.split("/")[-1])
                    self._send_json(200, {"sale": services.get_sale_detail(sale_id, user, self.db_path)})
                elif path == "/api/purchase-orders":
                    self._send_json(200, {"purchase_orders": services.list_purchase_orders(self.db_path)})
                elif path == "/api/analytics":
                    self._send_json(200, services.get_mis_analytics(user, self.db_path))
                elif path == "/api/audit-logs":
                    self._send_json(200, {"logs": services.list_audit_logs(user, db_path=self.db_path)})
                elif path == "/api/reports/ura-vat.csv":
                    csv_data = services.export_ura_vat_csv(user, self.db_path)
                    self._send_csv("kbhts_ura_vat_report.csv", csv_data)
                else:
                    self._send_json(404, {"error": f"Unknown API endpoint: {path}"})
            except Exception as exc:
                self._handle_api_error(exc)
            return

        # Serve static frontend files
        rel_path = "index.html" if path in ("/", "") else path.lstrip("/")
        safe_path = os.path.normpath(os.path.join(FRONTEND_DIR, rel_path))
        if not safe_path.startswith(os.path.normpath(FRONTEND_DIR)) or not os.path.isfile(safe_path):
            self.send_error(404, "File not found")
            return

        ctype, _ = mimetypes.guess_type(safe_path)
        with open(safe_path, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/auth/login":
                body = self._read_json_body()
                res = services.authenticate_user(body.get("username", ""), body.get("password", ""), self.db_path)
                self._send_json(200, res)
                return

            if path == "/api/auth/logout":
                services.logout_user(self._token())
                self._send_json(200, {"ok": True})
                return

            user = services.get_session_user(self._token())
            body = self._read_json_body()

            if path == "/api/sales":
                res = services.create_sale_or_quote(user, body, self.db_path)
                self._send_json(201, res)
            elif path.startswith("/api/sales/") and path.endswith("/dispatch"):
                sale_id = int(path.split("/")[3])
                self._send_json(200, services.mark_dispatched(user, sale_id, self.db_path))
            elif path == "/api/payments":
                self._send_json(201, services.record_payment(user, body, self.db_path))
            elif path == "/api/stock/adjust":
                self._send_json(200, services.adjust_stock(user, body, self.db_path))
            elif path == "/api/purchase-orders":
                self._send_json(201, services.create_purchase_order(user, body, self.db_path))
            elif path.startswith("/api/purchase-orders/") and path.endswith("/approve"):
                po_id = int(path.split("/")[3])
                self._send_json(200, services.approve_purchase_order(user, po_id, self.db_path))
            elif path.startswith("/api/purchase-orders/") and path.endswith("/receive"):
                po_id = int(path.split("/")[3])
                self._send_json(200, services.receive_purchase_order(user, po_id, self.db_path))
            else:
                self._send_json(404, {"error": f"Unknown API endpoint: {path}"})
        except Exception as exc:
            self._handle_api_error(exc)


def create_server(host: str = "127.0.0.1", port: int = 8080, db_path: str = DB_PATH) -> ThreadingHTTPServer:
    init_db(db_path)

    class BoundHandler(MISRequestHandler):
        pass

    BoundHandler.db_path = db_path
    return ThreadingHTTPServer((host, port), BoundHandler)
