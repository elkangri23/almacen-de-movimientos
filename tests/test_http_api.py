"""Pruebas HTTP contra el servidor local y su base de datos temporal."""

from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer

os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"

import app


class QuietHandler(app.Handler):
    def log_message(self, fmt: str, *args: object) -> None:
        pass


class HttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="almacen-test-http-")
        self.original_db_path = app.DB_PATH
        self.original_host = app.HOST
        self.original_port = app.PORT
        app.DB_PATH = Path(self.temporary_directory.name) / "inventory.sqlite"
        app.HOST = "127.0.0.1"
        app.initialize()
        self.server = ThreadingHTTPServer((app.HOST, 0), QuietHandler)
        app.PORT = self.server.server_address[1]
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=5)
        app.DB_PATH = self.original_db_path
        app.HOST = self.original_host
        app.PORT = self.original_port
        self.temporary_directory.cleanup()

    def request(
        self,
        method: str,
        path: str,
        payload: dict | str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, http.client.HTTPMessage, bytes]:
        request_headers = dict(headers or {})
        body = None
        if isinstance(payload, dict):
            body = json.dumps(payload).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        elif isinstance(payload, str):
            body = payload.encode("utf-8")
            request_headers.setdefault("Content-Type", "text/csv; charset=utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        try:
            connection.request(method, path, body=body, headers=request_headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def test_api_records_movement_once_and_returns_updated_inventory(self) -> None:
        status, _, body = self.request(
            "POST", "/api/items", {"sku": "API-01", "name": "Artículo API", "minimum_stock": 2}
        )
        self.assertEqual(status, 201)
        item_id = json.loads(body)["item"]["id"]
        movement = {
            "type": "RECEIPT",
            "quantity": 5,
            "reason": "Compra",
            "event_id": "15d8e480-4c0f-4eb6-9ba7-b56a1a1f8881",
            "expected_version": 0,
        }

        first_status, _, first_body = self.request("POST", f"/api/items/{item_id}/movements", movement)
        repeat_status, _, repeat_body = self.request("POST", f"/api/items/{item_id}/movements", movement)
        inventory_status, _, inventory_body = self.request("GET", "/api/items")

        self.assertEqual(first_status, 201)
        self.assertEqual(repeat_status, 200)
        self.assertEqual(json.loads(first_body)["event"]["id"], json.loads(repeat_body)["event"]["id"])
        self.assertEqual(inventory_status, 200)
        item = json.loads(inventory_body)["items"][0]
        self.assertEqual(item["id"], item_id)
        self.assertEqual(item["event_stock"], 5)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0], 1)

    def test_csv_import_preview_and_import_are_atomic(self) -> None:
        template_status, _, template_body = self.request("GET", "/api/items/template.csv")
        csv_content = (
            "codigo,articulo,ubicacion,stock_crud,stock_eventos,stock_minimo,motivo_stock_inicial\n"
            "A-01,Café,A-2,3,7,5,Recuento confirmado INC-2026-001\n"
        )
        preview_status, _, preview_body = self.request(
            "POST", "/api/items/import.csv/preview", csv_content
        )
        import_status, _, import_body = self.request("POST", "/api/items/import.csv", csv_content)
        duplicate_status, _, _ = self.request("POST", "/api/items/import.csv", csv_content)
        inventory_status, _, inventory_body = self.request("GET", "/api/items")

        self.assertEqual(preview_status, 200)
        self.assertEqual(template_status, 200)
        self.assertIn(b"motivo_stock_inicial", template_body)
        self.assertEqual(json.loads(preview_body)["items_previewed"], 1)
        self.assertEqual(import_status, 201)
        self.assertEqual(json.loads(import_body)["events_created"], 1)
        self.assertEqual(duplicate_status, 409)
        self.assertEqual(inventory_status, 200)
        items = json.loads(inventory_body)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["sku"], items[0]["event_stock"]), ("A-01", 7))
        with app.connect() as db:
            event = db.execute("SELECT reason FROM stock_events").fetchone()
        self.assertEqual(event["reason"], "Recuento confirmado INC-2026-001")

        invalid_reason = (
            "codigo,articulo,stock_eventos,motivo_stock_inicial\n"
            f"B-01,Artículo B,1,{'x' * 241}\n"
        )
        invalid_status, _, invalid_body = self.request(
            "POST", "/api/items/import.csv/preview", invalid_reason
        )
        self.assertEqual(invalid_status, 400)
        self.assertIn("motivo_stock_inicial admite hasta 240 caracteres", json.loads(invalid_body)["error"])

    def test_rejects_untrusted_host_and_sends_security_headers(self) -> None:
        host_status, _, _ = self.request("GET", "/api/items", headers={"Host": "evil.example"})
        page_status, page_headers, _ = self.request("GET", "/")
        icon_status, icon_headers, icon_body = self.request("GET", "/favicon.svg")

        self.assertEqual(host_status, 400)
        self.assertEqual(page_status, 200)
        self.assertEqual(icon_status, 200)
        self.assertTrue(icon_headers.get("Content-Type", "").startswith("image/svg+xml"))
        self.assertIn(b"<svg", icon_body)
        self.assertEqual(page_headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(page_headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-ancestors 'none'", page_headers.get("Content-Security-Policy", ""))

    def test_ipv6_loopback_serves_http_when_available(self) -> None:
        original_host, original_port = app.HOST, app.PORT
        try:
            server = app.create_http_server("::1", 0, QuietHandler)
        except OSError as error:
            self.skipTest(f"IPv6 loopback no está disponible en este entorno: {error}")
        app.HOST = "::1"
        app.PORT = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        connection = http.client.HTTPConnection("::1", app.PORT, timeout=5)
        try:
            connection.request("GET", "/api/items")
            response = connection.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(body["items"], [])
        finally:
            connection.close()
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=5)
            app.HOST, app.PORT = original_host, original_port


if __name__ == "__main__":
    unittest.main()
