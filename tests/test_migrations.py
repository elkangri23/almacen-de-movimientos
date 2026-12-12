"""Pruebas aisladas de migración de esquemas SQLite anteriores."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path

os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"

import app


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="almacen-test-migration-")
        self.original_db_path = app.DB_PATH
        app.DB_PATH = Path(self.temporary_directory.name) / "legacy.sqlite"

    def tearDown(self) -> None:
        app.DB_PATH = self.original_db_path
        self.temporary_directory.cleanup()

    def test_initialize_migrates_legacy_columns_and_populates_event_snapshots(self) -> None:
        legacy = sqlite3.connect(app.DB_PATH)
        try:
            legacy.executescript(
                """
                CREATE TABLE items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sku TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    crud_stock INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE stock_projection (
                    item_id INTEGER PRIMARY KEY REFERENCES items(id),
                    quantity INTEGER NOT NULL DEFAULT 0,
                    version INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE stock_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    item_id INTEGER NOT NULL REFERENCES items(id),
                    version INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    UNIQUE(item_id, version)
                );
                INSERT INTO items(id, sku, name, crud_stock, created_at)
                    VALUES (1, 'LEGACY-01', 'Artículo legado', 4, '2026-01-01T00:00:00+00:00');
                INSERT INTO stock_projection(item_id, quantity, version, updated_at)
                    VALUES (1, 4, 1, '2026-01-01T00:00:00+00:00');
                """
            )
            legacy.execute(
                """INSERT INTO stock_events(event_id, item_id, version, event_type, quantity, reason, occurred_at)
                   VALUES (?, 1, 1, 'RECEIPT', 4, 'Apertura', '2026-01-01T00:00:00+00:00')""",
                (str(uuid.uuid4()),),
            )
            legacy.commit()
        finally:
            legacy.close()

        app.initialize()
        db = app.connect()
        try:
            item = db.execute("SELECT * FROM items WHERE id = 1").fetchone()
            event = db.execute("SELECT * FROM stock_events WHERE item_id = 1").fetchone()
            item_columns = {row[1] for row in db.execute("PRAGMA table_info(items)")}
            event_columns = {row[1] for row in db.execute("PRAGMA table_info(stock_events)")}
            self.assertTrue({"location", "minimum_stock", "archived_at"}.issubset(item_columns))
            self.assertTrue({"target_stock", "schema_version", "item_sku", "item_name", "item_location"}.issubset(event_columns))
            self.assertEqual((item["location"], item["minimum_stock"], item["archived_at"]), ("", 0, None))
            self.assertEqual((event["item_sku"], event["item_name"], event["item_location"]), ("LEGACY-01", "Artículo legado", ""))
            self.assertTrue(app.audit_projection(db)["consistent"])
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
