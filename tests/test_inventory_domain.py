"""Pruebas aisladas de las reglas centrales del registro de movimientos."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"

import app


class InventoryDomainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="almacen-test-domain-")
        self.original_db_path = app.DB_PATH
        app.DB_PATH = Path(self.temporary_directory.name) / "inventory.sqlite"
        app.initialize()
        self.db = app.connect()
        self.item = app.create_item(self.db, {"sku": "ITEM-01", "name": "Artículo de prueba"})

    def tearDown(self) -> None:
        self.db.close()
        app.DB_PATH = self.original_db_path
        self.temporary_directory.cleanup()

    def test_idempotent_receipt_does_not_duplicate_event_or_stock(self) -> None:
        event_id = "15d8e480-4c0f-4eb6-9ba7-b56a1a1f8881"
        first_event, created = app.record_event(
            self.db, self.item["id"], "RECEIPT", 8, "Compra", event_id, expected_version=0
        )
        repeated_event, repeated = app.record_event(
            self.db, self.item["id"], "RECEIPT", 8, "Compra", event_id, expected_version=0
        )

        self.assertTrue(created)
        self.assertFalse(repeated)
        self.assertEqual(first_event["id"], repeated_event["id"])
        projection = self.db.execute(
            "SELECT quantity, version FROM stock_projection WHERE item_id = ?", (self.item["id"],)
        ).fetchone()
        self.assertEqual((projection["quantity"], projection["version"]), (8, 1))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0], 1)

    def test_idempotency_key_cannot_be_reused_for_different_request(self) -> None:
        event_id = "15d8e480-4c0f-4eb6-9ba7-b56a1a1f8881"
        app.record_event(self.db, self.item["id"], "RECEIPT", 8, "Compra", event_id)

        with self.assertRaises(app.DomainError) as raised:
            app.record_event(self.db, self.item["id"], "RECEIPT", 9, "Compra", event_id)

        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0], 1)

    def test_rejects_stale_version_and_negative_result(self) -> None:
        app.record_event(self.db, self.item["id"], "RECEIPT", 4, "Compra", expected_version=0)

        with self.assertRaises(app.DomainError) as stale_version:
            app.record_event(self.db, self.item["id"], "RECEIPT", 1, "Compra", expected_version=0)
        with self.assertRaises(app.DomainError) as negative_stock:
            app.record_event(self.db, self.item["id"], "CONSUMPTION", 5, "Consumo", expected_version=1)

        self.assertEqual(stale_version.exception.status, 409)
        self.assertEqual(negative_stock.exception.status, 409)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0], 1)

    def test_rebuild_recovers_projection_from_events(self) -> None:
        app.record_event(self.db, self.item["id"], "RECEIPT", 8, "Compra")
        self.db.execute(
            "UPDATE stock_projection SET quantity = 2, version = 0 WHERE item_id = ?", (self.item["id"],)
        )
        self.db.commit()

        result = app.rebuild_projection(self.db, self.item["id"])

        projection = self.db.execute(
            "SELECT quantity, version FROM stock_projection WHERE item_id = ?", (self.item["id"],)
        ).fetchone()
        self.assertEqual(result["rebuilt_items"], 1)
        self.assertEqual((projection["quantity"], projection["version"]), (8, 1))
        self.assertTrue(app.audit_projection(self.db)["consistent"])

    def test_concurrent_retry_with_same_idempotency_key_creates_one_event(self) -> None:
        event_id = "15d8e480-4c0f-4eb6-9ba7-b56a1a1f8881"
        barrier = threading.Barrier(2)

        def submit_movement() -> tuple[dict, bool]:
            db = app.connect()
            try:
                barrier.wait(timeout=5)
                return app.record_event(
                    db,
                    self.item["id"],
                    "RECEIPT",
                    6,
                    "Compra concurrente",
                    event_id,
                    expected_version=0,
                )
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: submit_movement(), range(2)))

        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0], 1)
        projection = self.db.execute(
            "SELECT quantity, version FROM stock_projection WHERE item_id = ?", (self.item["id"],)
        ).fetchone()
        self.assertEqual((projection["quantity"], projection["version"]), (6, 1))


if __name__ == "__main__":
    unittest.main()
