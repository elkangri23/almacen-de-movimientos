"""Pruebas aisladas del flujo de validación y restauración SQLite."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"

import app
import restore_backup


class RestoreBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="almacen-test-restore-")
        self.root = Path(self.temporary_directory.name)
        self.original_db_path = app.DB_PATH
        self.target_path = self.root / "actual.sqlite"
        self.backup_path = self.create_database(self.root / "origen.sqlite", "COPIA-01")
        self.create_database(self.target_path, "ACTUAL-01")
        app.DB_PATH = self.target_path

    def tearDown(self) -> None:
        app.DB_PATH = self.original_db_path
        self.temporary_directory.cleanup()

    def create_database(self, path: Path | str, sku: str) -> Path:
        database_path = Path(path)
        previous_path = app.DB_PATH
        app.DB_PATH = database_path
        try:
            app.initialize()
            db = app.connect()
            try:
                app.create_item(db, {"sku": sku, "name": f"Artículo {sku}"})
            finally:
                db.close()
            return database_path
        finally:
            app.DB_PATH = previous_path

    def add_receipt(self, path: Path, quantity: int = 4) -> None:
        previous_path = app.DB_PATH
        app.DB_PATH = path
        try:
            db = app.connect()
            try:
                item_id = db.execute("SELECT id FROM items LIMIT 1").fetchone()[0]
                app.record_event(db, item_id, "RECEIPT", quantity, "Compra de prueba")
            finally:
                db.close()
        finally:
            app.DB_PATH = previous_path

    def item_skus(self, path: Path) -> list[str]:
        with sqlite3.connect(path) as db:
            return [row[0] for row in db.execute("SELECT sku FROM items ORDER BY id")]

    def create_backup_file(self, database_path: Path, filename: str) -> Path:
        backup_path = self.root / filename
        source = sqlite3.connect(database_path)
        destination = sqlite3.connect(backup_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
        return backup_path

    def test_check_validates_without_changing_target_or_source(self) -> None:
        backup = self.create_backup_file(self.backup_path, "copia.sqlite")
        source_hash = hashlib.sha256(backup.read_bytes()).hexdigest()
        target_before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = restore_backup.main(["--check", str(backup)])

        self.assertEqual(result, 0)
        self.assertEqual(self.item_skus(self.target_path), ["ACTUAL-01"])
        self.assertEqual(self.target_path.read_bytes(), target_before)
        self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), source_hash)
        self.assertIn("no se ha modificado", output.getvalue())

    def test_rejects_backup_with_wrong_filename_checksum_prefix(self) -> None:
        backup = self.create_backup_file(self.backup_path, "almacen-copia-20261212-120000-000000000000.sqlite")
        before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            result = restore_backup.main(["--check", str(backup)])

        self.assertEqual(result, 1)
        self.assertEqual(self.target_path.read_bytes(), before)
        self.assertIn("SHA-256 no coincide", output.getvalue())

    def test_eof_confirmation_cancels_without_touching_target(self) -> None:
        backup = self.create_backup_file(self.backup_path, "copia.sqlite")
        before = self.target_path.read_bytes()

        output = io.StringIO()
        with patch("builtins.input", side_effect=EOFError), contextlib.redirect_stdout(output):
            result = restore_backup.main([str(backup)])

        self.assertEqual(result, 1)
        self.assertEqual(self.target_path.read_bytes(), before)
        self.assertEqual(list(self.root.glob("*antes-restauracion*")), [])
        self.assertIn("no se recibió confirmación", output.getvalue())

    def test_restore_replaces_target_and_preserves_previous_database(self) -> None:
        backup = self.create_backup_file(self.backup_path, "copia.sqlite")

        output = io.StringIO()
        with patch("builtins.input", return_value="RESTAURAR"), contextlib.redirect_stdout(output):
            result = restore_backup.main([str(backup)])

        self.assertEqual(result, 0)
        self.assertEqual(self.item_skus(self.target_path), ["COPIA-01"])
        preserved_databases = list(self.root.glob("actual-antes-restauracion-*.sqlite"))
        self.assertEqual(len(preserved_databases), 1)
        self.assertEqual(self.item_skus(preserved_databases[0]), ["ACTUAL-01"])
        self.assertIn("Base restaurada", output.getvalue())

    def test_rejects_non_sqlite_file_without_changing_target(self) -> None:
        invalid_backup = self.root / "no-es-sqlite.sqlite"
        invalid_backup.write_text("no es una base SQLite", encoding="utf-8")
        before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            result = restore_backup.main(["--check", str(invalid_backup)])

        self.assertEqual(result, 1)
        self.assertEqual(self.item_skus(self.target_path), ["ACTUAL-01"])
        self.assertIn("No se pudo leer o validar", output.getvalue())

    def test_repairs_projection_only_in_temporary_copy_before_restore(self) -> None:
        self.add_receipt(self.backup_path)
        source = sqlite3.connect(self.backup_path)
        try:
            source.execute("UPDATE stock_projection SET quantity = 99")
            source.commit()
        finally:
            source.close()
        backup = self.create_backup_file(self.backup_path, "proyeccion-desfasada.sqlite")
        backup_hash = hashlib.sha256(backup.read_bytes()).hexdigest()
        target_before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            check_result = restore_backup.main(["--check", str(backup)])
        self.assertEqual(check_result, 0)
        self.assertIn("La proyección se reconstruyó", output.getvalue())
        self.assertEqual(self.target_path.read_bytes(), target_before)
        self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), backup_hash)

        with patch("builtins.input", return_value="RESTAURAR"), contextlib.redirect_stdout(io.StringIO()):
            restore_result = restore_backup.main([str(backup)])
        self.assertEqual(restore_result, 0)
        with sqlite3.connect(self.target_path) as restored:
            self.assertEqual(restored.execute("SELECT quantity FROM stock_projection").fetchone()[0], 4)

    def test_inconsistent_event_log_requires_explicit_flag_and_acknowledgement(self) -> None:
        self.add_receipt(self.backup_path)
        source = sqlite3.connect(self.backup_path)
        try:
            source.execute("DROP TRIGGER stock_events_reject_update")
            source.execute("UPDATE stock_events SET version = 2")
            source.commit()
        finally:
            source.close()
        backup = self.create_backup_file(self.backup_path, "historial-incoherente.sqlite")
        report_path = self.root / "informe-auditoria.json"
        target_before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            check_result = restore_backup.main(["--check", str(backup), "--report", str(report_path)])
        self.assertEqual(check_result, 1)
        self.assertIn("incidencias en el historial", output.getvalue())
        audit_report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(audit_report["sha256"], hashlib.sha256(backup.read_bytes()).hexdigest())
        self.assertFalse(audit_report["consistent"])
        self.assertEqual(audit_report["mismatch_count"], 1)
        self.assertEqual(audit_report["mismatches"][0]["invalid_version_event"]["actual_version"], 2)
        self.assertEqual(self.target_path.read_bytes(), target_before)

        with (
            patch("builtins.input") as confirmation,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            default_result = restore_backup.main([str(backup)])
        self.assertEqual(default_result, 1)
        confirmation.assert_not_called()
        self.assertEqual(self.target_path.read_bytes(), target_before)

        with patch("builtins.input", side_effect=["RESTAURAR", "NO"]), contextlib.redirect_stdout(io.StringIO()):
            missing_ack_result = restore_backup.main(["--allow-inconsistent", str(backup)])
        self.assertEqual(missing_ack_result, 1)
        self.assertEqual(self.target_path.read_bytes(), target_before)

        with patch(
            "builtins.input",
            side_effect=["RESTAURAR", "RESTAURAR HISTORIAL INCOHERENTE"],
        ), contextlib.redirect_stdout(io.StringIO()):
            explicit_result = restore_backup.main(["--allow-inconsistent", str(backup)])
        self.assertEqual(explicit_result, 0)
        self.assertEqual(self.item_skus(self.target_path), ["COPIA-01"])

    def test_audit_report_does_not_overwrite_existing_file(self) -> None:
        backup = self.create_backup_file(self.backup_path, "copia.sqlite")
        report_path = self.root / "informe.json"
        report_path.write_text("conservar", encoding="utf-8")
        target_before = self.target_path.read_bytes()

        output = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(output):
            result = restore_backup.main(["--check", str(backup), "--report", str(report_path)])

        self.assertEqual(result, 1)
        self.assertEqual(report_path.read_text(encoding="utf-8"), "conservar")
        self.assertEqual(self.target_path.read_bytes(), target_before)
        self.assertIn("no se sobrescribirá", output.getvalue())


if __name__ == "__main__":
    unittest.main()
