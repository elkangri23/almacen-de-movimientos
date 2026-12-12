"""Small inventory demo: mutable CRUD stock beside an event-sourced ledger."""

from __future__ import annotations

import json
import csv
import hashlib
import io
import ipaddress
import os
import re
import sqlite3
import socket
import tempfile
import unicodedata
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
HOST = os.environ.get("INVENTORY_HOST", "127.0.0.1").strip()


def configured_database_path(value: str | None) -> Path:
    if value is None:
        return ROOT / "data" / "inventory.db"
    if not value.strip():
        raise SystemExit("INVENTORY_DB debe indicar una ruta de archivo SQLite y no puede estar vacía.")
    path = Path(value).expanduser()
    if path.exists() and path.is_dir():
        raise SystemExit("INVENTORY_DB debe indicar la ruta a un archivo, no a un directorio.")
    if path.parent.exists() and not path.parent.is_dir():
        raise SystemExit("El directorio padre de INVENTORY_DB no es un directorio válido.")
    return path


def configured_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as error:
        raise SystemExit("INVENTORY_PORT debe ser un entero entre 1 y 65535.") from error
    if not 1 <= port <= 65535:
        raise SystemExit("INVENTORY_PORT debe ser un entero entre 1 y 65535.")
    return port


def is_loopback_host(value: str) -> bool:
    if value.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def ip_address(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def is_ipv6_host(value: str) -> bool:
    return isinstance(ip_address(value), ipaddress.IPv6Address)


def normalize_host(value: str) -> str:
    address = ip_address(value)
    return address.compressed.casefold() if address is not None else value.casefold()


def is_unspecified_host(value: str) -> bool:
    address = ip_address(value)
    return address is not None and address.is_unspecified


class IPv6ThreadingHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        if len(self.server_address) == 2:
            self.server_address = (*self.server_address, 0, 0)
        super().server_bind()


def create_http_server(host: str, port: int, handler):
    server_class = IPv6ThreadingHTTPServer if is_ipv6_host(host) else ThreadingHTTPServer
    return server_class((host, port), handler)


DB_PATH = configured_database_path(os.environ.get("INVENTORY_DB"))
PORT = configured_port(os.environ.get("INVENTORY_PORT", "8000"))
if not HOST.strip():
    raise SystemExit("INVENTORY_HOST no puede estar vacío.")
configured_address = ip_address(HOST)
if ":" in HOST and not isinstance(configured_address, ipaddress.IPv6Address):
    raise SystemExit("INVENTORY_HOST debe ser un nombre o una dirección IP válida.")
if isinstance(configured_address, ipaddress.IPv6Address) and configured_address.scope_id is not None:
    raise SystemExit("INVENTORY_HOST no admite identificadores de zona IPv6.")
MAX_SAFE_INTEGER = (1 << 53) - 1
EVENTS_WITH_BALANCES_SQL = """
    SELECT source.*,
           SUM(CASE WHEN source.event_type='CONSUMPTION' THEN -source.quantity ELSE source.quantity END)
               OVER (PARTITION BY source.item_id ORDER BY source.id
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS stock_after
    FROM stock_events source
"""


class DomainError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def spreadsheet_safe_text(value: object) -> str:
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def matches_csv_snapshot(current: object, supplied: str) -> bool:
    current_text = str(current or "").strip()
    supplied_text = supplied.strip()
    return normalize_search_text(current_text) == normalize_search_text(supplied_text) or (
        normalize_search_text(spreadsheet_safe_text(current_text)) == normalize_search_text(supplied_text)
    )


def is_database_busy(error: sqlite3.OperationalError) -> bool:
    error_code = getattr(error, "sqlite_errorcode", None)
    base_code = error_code & 0xFF if isinstance(error_code, int) else None
    return base_code in {5, 6} or any(marker in str(error).casefold() for marker in ("locked", "busy"))


def send_database_busy(handler: BaseHTTPRequestHandler) -> None:
    handler.send_json(
        503,
        {"error": "El almacén está ocupado por otra operación. Espera un segundo e inténtalo de nuevo."},
        headers={"Retry-After": "1"},
    )


def like_contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def normalize_search_text(value: object) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value)).casefold()
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def parse_date_filter(params: dict[str, list[str]], key: str) -> str | None:
    value = params.get(key, [None])[0]
    if value is None:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise DomainError(f"{key} debe tener formato AAAA-MM-DD")
    if parsed.isoformat() != value:
        raise DomainError(f"{key} debe tener formato AAAA-MM-DD")
    return value


def normalize_event_id(value: object | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError("La clave de idempotencia debe ser un UUID válido")
    try:
        return str(uuid.UUID(value.strip()))
    except ValueError:
        raise DomainError("La clave de idempotencia debe ser un UUID válido")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.create_function("normalize_search_text", 1, normalize_search_text, deterministic=True)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


def utc_file_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%fZ")


def create_database_backup() -> tuple[bytes, str, str]:
    source = connect()
    try:
        with tempfile.TemporaryDirectory(prefix="almacen-backup-") as temporary_directory:
            backup_path = Path(temporary_directory) / "inventory.sqlite"
            destination = sqlite3.connect(backup_path)
            try:
                source.backup(destination)
                integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise sqlite3.DatabaseError("El backup no superó la comprobación de integridad")
            finally:
                destination.close()
            payload = backup_path.read_bytes()
    finally:
        source.close()
    checksum = hashlib.sha256(payload).hexdigest()
    filename = f"almacen-copia-{utc_file_timestamp()}-{checksum[:12]}.sqlite"
    return payload, filename, checksum


def csv_snapshot_filename(stem: str) -> str:
    return f"{stem}-{utc_file_timestamp()}.csv"


def initialize() -> None:
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                crud_stock INTEGER NOT NULL DEFAULT 0 CHECK (crud_stock >= 0),
                minimum_stock INTEGER NOT NULL DEFAULT 0 CHECK (minimum_stock >= 0),
                archived_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stock_projection (
                item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
                version INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stock_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                item_id INTEGER NOT NULL REFERENCES items(id),
                version INTEGER NOT NULL,
                schema_version INTEGER NOT NULL DEFAULT 1,
                event_type TEXT NOT NULL CHECK (event_type IN ('RECEIPT', 'CONSUMPTION', 'ADJUSTMENT')),
                quantity INTEGER NOT NULL CHECK (quantity <> 0),
                target_stock INTEGER,
                reason TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                item_sku TEXT NOT NULL DEFAULT '',
                item_name TEXT NOT NULL DEFAULT '',
                item_location TEXT NOT NULL DEFAULT '',
                UNIQUE(item_id, version)
            );
            CREATE INDEX IF NOT EXISTS idx_events_item_id ON stock_events(item_id, id DESC);
            CREATE INDEX IF NOT EXISTS idx_events_item_occurred_at ON stock_events(item_id, occurred_at DESC);
            CREATE TRIGGER IF NOT EXISTS stock_events_reject_update
            BEFORE UPDATE ON stock_events
            BEGIN
                SELECT RAISE(ABORT, 'stock_events are immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS stock_events_reject_delete
            BEFORE DELETE ON stock_events
            BEGIN
                SELECT RAISE(ABORT, 'stock_events are immutable');
            END;
            """
        )
        columns = {row["name"] for row in db.execute("PRAGMA table_info(stock_events)")}
        if "target_stock" not in columns:
            db.execute("ALTER TABLE stock_events ADD COLUMN target_stock INTEGER")
        if "schema_version" not in columns:
            db.execute("ALTER TABLE stock_events ADD COLUMN schema_version INTEGER NOT NULL DEFAULT 1")
        item_columns = {row["name"] for row in db.execute("PRAGMA table_info(items)")}
        if "minimum_stock" not in item_columns:
            db.execute("ALTER TABLE items ADD COLUMN minimum_stock INTEGER NOT NULL DEFAULT 0 CHECK (minimum_stock >= 0)")
        if "location" not in item_columns:
            db.execute("ALTER TABLE items ADD COLUMN location TEXT NOT NULL DEFAULT ''")
        if "archived_at" not in item_columns:
            db.execute("ALTER TABLE items ADD COLUMN archived_at TEXT")
        snapshot_columns = {"item_sku", "item_name", "item_location"}
        missing_snapshot_columns = snapshot_columns - columns
        if missing_snapshot_columns:
            db.execute("DROP TRIGGER IF EXISTS stock_events_reject_update")
            for column in sorted(missing_snapshot_columns):
                db.execute(f"ALTER TABLE stock_events ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            db.execute(
                """UPDATE stock_events
                   SET item_sku=(SELECT sku FROM items WHERE items.id=stock_events.item_id),
                       item_name=(SELECT name FROM items WHERE items.id=stock_events.item_id),
                       item_location=(SELECT location FROM items WHERE items.id=stock_events.item_id)"""
            )
            db.execute(
                """CREATE TRIGGER stock_events_reject_update
                   BEFORE UPDATE ON stock_events
                   BEGIN
                       SELECT RAISE(ABORT, 'stock_events are immutable');
                   END"""
            )


def item_or_404(db: sqlite3.Connection, item_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise DomainError("No existe ese artículo", 404)
    return row


def text_field(data: dict, key: str, label: str, default: str = "") -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise DomainError(f"{label} debe ser texto")
    return value.strip()


def create_item(db: sqlite3.Connection, data: dict) -> dict:
    sku = text_field(data, "sku", "El código")
    name = text_field(data, "name", "El nombre")
    location = text_field(data, "location", "La ubicación")
    if not sku or len(sku) > 40:
        raise DomainError("El código es obligatorio y debe tener 40 caracteres como máximo")
    if not name or len(name) > 120:
        raise DomainError("El nombre es obligatorio y debe tener 120 caracteres como máximo")
    if len(location) > 80:
        raise DomainError("La ubicación debe tener 80 caracteres como máximo")
    minimum_stock = data.get("minimum_stock", 0)
    if isinstance(minimum_stock, bool) or not isinstance(minimum_stock, int) or not 0 <= minimum_stock <= MAX_SAFE_INTEGER:
        raise DomainError(f"El stock mínimo debe ser un entero entre 0 y {MAX_SAFE_INTEGER}")
    stamp = now()
    normalized_sku = normalize_search_text(sku)
    db.execute("BEGIN IMMEDIATE")
    try:
        existing_skus = db.execute("SELECT sku FROM items").fetchall()
        if any(normalize_search_text(row["sku"]) == normalized_sku for row in existing_skus):
            raise DomainError("Ya existe un artículo con ese código", 409)
        cur = db.execute(
            "INSERT INTO items(sku, name, location, minimum_stock, created_at) VALUES (?, ?, ?, ?, ?)",
            (sku, name, location, minimum_stock, stamp),
        )
        item_id = cur.lastrowid
        db.execute(
            "INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, 0, 0, ?)",
            (item_id, stamp),
        )
        db.commit()
    except sqlite3.IntegrityError as error:
        db.rollback()
        raise DomainError("Ya existe un artículo con ese código", 409) from error
    except Exception:
        db.rollback()
        raise
    return get_item(db, item_id)


def update_item_details(db: sqlite3.Connection, item_id: int, data: dict) -> dict:
    sku = text_field(data, "sku", "El código")
    name = text_field(data, "name", "El nombre")
    if not sku or len(sku) > 40:
        raise DomainError("El código es obligatorio y debe tener 40 caracteres como máximo")
    if not name or len(name) > 120:
        raise DomainError("El nombre es obligatorio y debe tener 120 caracteres como máximo")
    normalized_sku = normalize_search_text(sku)
    db.execute("BEGIN IMMEDIATE")
    try:
        item = item_or_404(db, item_id)
        if item["archived_at"] is not None:
            raise DomainError("El artículo está archivado; restáuralo antes de modificarlo", 409)
        for key, column in (("expected_sku", "sku"), ("expected_name", "name")):
            if key not in data:
                continue
            expected_value = data[key]
            if not isinstance(expected_value, str):
                raise DomainError(f"{key} no es válido")
            if expected_value != item[column]:
                raise DomainError("El código o nombre cambió en otra sesión. Recarga el catálogo y revisa el artículo antes de guardar.", 409)
        existing_skus = db.execute("SELECT id, sku FROM items WHERE id != ?", (item_id,)).fetchall()
        if any(normalize_search_text(row["sku"]) == normalized_sku for row in existing_skus):
            raise DomainError("Ya existe un artículo con ese código", 409)
        db.execute("UPDATE items SET sku=?, name=? WHERE id=?", (sku, name, item_id))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_item(db, item_id)


def prepare_items_csv(content: str) -> tuple[list[dict], list[str]]:
    ignored_headers = []
    try:
        content = content.lstrip("\ufeff")
        try:
            delimiter = csv.Sniffer().sniff(content[:4096], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter, strict=True)
        if not reader.fieldnames:
            raise DomainError("El CSV debe incluir encabezados")
        original_headers = list(reader.fieldnames)
        headers = [
            "_".join(normalize_search_text(header.strip()).replace("-", " ").split()) if header else ""
            for header in reader.fieldnames
        ]
        if len(set(headers)) != len(headers):
            raise DomainError("El CSV contiene encabezados duplicados")
        reader.fieldnames = headers
        required = {"codigo", "articulo"}
        if not required.issubset(headers):
            raise DomainError("El CSV debe incluir las columnas codigo y articulo")
        recognized_headers = required | {
            "ubicacion", "stock_crud", "stock_eventos", "stock_minimo", "item_id",
            "motivo_stock_inicial", "stock_bajo", "archivado", "diferencia_crud_menos_eventos", "version_eventos",
        }
        ignored_headers = [
            original_headers[index].strip()
            for index, header in enumerate(headers)
            if header not in recognized_headers
        ]
        prepared = []
        batch_skus = set()
        rows_seen = 0
        for row in reader:
            rows_seen += 1
            if rows_seen > 10_000:
                raise DomainError("El CSV admite un máximo de 10.000 filas")
            line_number = reader.line_num
            if None in row:
                raise DomainError(f"Fila {line_number}: hay más valores que columnas")
            values = {key: (value or "").strip() for key, value in row.items()}
            if not any(values.values()):
                continue
            repeated_header = len(headers) > 2 and all(
                normalize_search_text(values.get(header, "")) == normalize_search_text((original_header or "").strip())
                for header, original_header in zip(headers, original_headers)
            )
            if repeated_header:
                raise DomainError(f"Fila {line_number}: el CSV contiene encabezados repetidos")
            sku = values.get("codigo", "")
            name = values.get("articulo", "")
            location = values.get("ubicacion", "")
            if not sku or len(sku) > 40:
                raise DomainError(f"Fila {line_number}: codigo es obligatorio y admite hasta 40 caracteres")
            if not name or len(name) > 120:
                raise DomainError(f"Fila {line_number}: articulo es obligatorio y admite hasta 120 caracteres")
            if len(location) > 80:
                raise DomainError(f"Fila {line_number}: ubicacion admite hasta 80 caracteres")

            row_values = {"sku": sku, "name": name, "location": location}
            for column, field_name in (("stock_crud", "stock_crud"), ("stock_eventos", "stock_eventos"), ("stock_minimo", "stock_minimo")):
                raw_value = values.get(column, "")
                try:
                    number = int(raw_value or "0")
                except ValueError:
                    raise DomainError(f"Fila {line_number}: {field_name} debe ser un entero no negativo")
                if not 0 <= number <= MAX_SAFE_INTEGER:
                    raise DomainError(f"Fila {line_number}: {field_name} debe estar entre 0 y {MAX_SAFE_INTEGER}")
                row_values[column] = number

            opening_reason = values.get("motivo_stock_inicial", "")
            if len(opening_reason) > 240:
                raise DomainError(f"Fila {line_number}: motivo_stock_inicial admite hasta 240 caracteres")
            row_values["motivo_stock_inicial"] = opening_reason

            normalized_sku = normalize_search_text(sku)
            if normalized_sku in batch_skus:
                raise DomainError(f"Fila {line_number}: el codigo {sku} está repetido en el CSV", 409)
            batch_skus.add(normalized_sku)
            prepared.append(row_values)
            if len(prepared) > 500:
                raise DomainError("El CSV admite un máximo de 500 artículos")
    except csv.Error as error:
        raise DomainError(f"CSV no válido: {error}")

    if not prepared:
        raise DomainError("El CSV no contiene artículos para importar")
    return prepared, ignored_headers


def preview_items_csv(db: sqlite3.Connection, content: str) -> dict:
    prepared, ignored_headers = prepare_items_csv(content)
    existing_skus = {
        normalize_search_text(row["sku"])
        for row in db.execute("SELECT sku FROM items")
    }
    duplicate = next((row["sku"] for row in prepared if normalize_search_text(row["sku"]) in existing_skus), None)
    if duplicate:
        raise DomainError(f"Ya existe un artículo con el código {duplicate}", 409)
    return {
        "items_previewed": len(prepared),
        "opening_stock_items": sum(row["stock_eventos"] > 0 for row in prepared),
        "crud_stock_total": str(sum(row["stock_crud"] for row in prepared)),
        "event_stock_total": str(sum(row["stock_eventos"] for row in prepared)),
        "sample": prepared[:5],
        "ignored_columns": ignored_headers,
    }


def import_items_csv(db: sqlite3.Connection, content: str) -> dict:
    prepared, ignored_headers = prepare_items_csv(content)
    db.execute("BEGIN IMMEDIATE")
    try:
        existing_skus = {
            normalize_search_text(row["sku"])
            for row in db.execute("SELECT sku FROM items")
        }
        duplicate = next((row["sku"] for row in prepared if normalize_search_text(row["sku"]) in existing_skus), None)
        if duplicate:
            raise DomainError(f"Ya existe un artículo con el código {duplicate}", 409)

        events_created = 0
        for row in prepared:
            stamp = now()
            cursor = db.execute(
                "INSERT INTO items(sku, name, location, crud_stock, minimum_stock, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (row["sku"], row["name"], row["location"], row["stock_crud"], row["stock_minimo"], stamp),
            )
            item_id = cursor.lastrowid
            event_stock = row["stock_eventos"]
            version = 1 if event_stock else 0
            db.execute(
                "INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, ?, ?, ?)",
                (item_id, event_stock, version, stamp),
            )
            if event_stock:
                db.execute(
                    """INSERT INTO stock_events(event_id, item_id, version, schema_version, event_type,
                       quantity, target_stock, reason, occurred_at, item_sku, item_name, item_location)
                       VALUES (?, ?, 1, 1, 'RECEIPT', ?, NULL, ?, ?, ?, ?, ?)""",
                    (str(uuid.uuid4()), item_id, event_stock,
                     row["motivo_stock_inicial"] or "Stock inicial importado desde CSV", stamp,
                     row["sku"], row["name"], row["location"]),
                )
                events_created += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "items_created": len(prepared),
        "events_created": events_created,
        "ignored_columns": ignored_headers,
    }


def prepare_count_sheet(content: str) -> tuple[list[dict], int]:
    try:
        content = content.lstrip("\ufeff")
        try:
            delimiter = csv.Sniffer().sniff(content[:4096], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter, strict=True)
        if not reader.fieldnames:
            raise DomainError("La hoja de recuento debe incluir encabezados")
        headers = [
            "_".join(normalize_search_text(header.strip()).replace("-", " ").split()) if header else ""
            for header in reader.fieldnames
        ]
        if len(set(headers)) != len(headers):
            raise DomainError("La hoja de recuento contiene encabezados duplicados")
        reader.fieldnames = headers
        required = {"event_id", "item_id", "codigo", "ubicacion", "version_eventos", "stock_eventos_actual", "recuento_fisico"}
        if not required.issubset(headers):
            raise DomainError("La hoja debe incluir event_id, item_id, codigo, ubicacion, version_eventos, stock_eventos_actual y recuento_fisico")
        prepared = []
        seen_items = set()
        seen_events = set()
        skipped = 0
        rows_seen = 0
        for row in reader:
            rows_seen += 1
            if rows_seen > 10_000:
                raise DomainError("La hoja admite un máximo de 10.000 filas")
            line_number = reader.line_num
            if None in row:
                raise DomainError(f"Fila {line_number}: hay más valores que columnas")
            values = {key: (value or "").strip() for key, value in row.items()}
            if not any(values.values()):
                continue
            target_raw = values.get("recuento_fisico", "")
            if not target_raw:
                skipped += 1
                continue
            event_id = normalize_event_id(values.get("event_id"))
            item_id = parse_positive_id(values.get("item_id"))
            try:
                expected_version = int(values.get("version_eventos", ""))
                expected_stock = int(values.get("stock_eventos_actual", ""))
                target_stock = int(target_raw)
            except ValueError:
                raise DomainError(f"Fila {line_number}: versión, stock actual y recuento deben ser enteros")
            if not 0 <= expected_version <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: version_eventos no es válida")
            if not 0 <= expected_stock <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: stock_eventos_actual no es válido")
            if not 0 <= target_stock <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: recuento_fisico debe estar entre 0 y {MAX_SAFE_INTEGER}")
            reason = values.get("observaciones", "") or "Recuento físico importado desde hoja CSV"
            if len(reason) > 240:
                raise DomainError(f"Fila {line_number}: observaciones admite hasta 240 caracteres")
            if item_id in seen_items:
                raise DomainError(f"Fila {line_number}: el artículo {item_id} aparece más de una vez", 409)
            if event_id in seen_events:
                raise DomainError(f"Fila {line_number}: event_id está repetido", 409)
            seen_items.add(item_id)
            seen_events.add(event_id)
            prepared.append({
                "line_number": line_number,
                "event_id": event_id,
                "item_id": item_id,
                "sku": values.get("codigo", ""),
                "location": values.get("ubicacion", ""),
                "expected_version": expected_version,
                "expected_stock": expected_stock,
                "target_stock": target_stock,
                "reason": reason,
            })
    except csv.Error as error:
        raise DomainError(f"CSV no válido: {error}")
    if not prepared:
        raise DomainError("No hay recuentos físicos rellenados en la hoja")
    return prepared, skipped


def prepare_minimum_stock_sheet(content: str) -> tuple[list[dict], int]:
    try:
        content = content.lstrip("\ufeff")
        try:
            delimiter = csv.Sniffer().sniff(content[:4096], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter, strict=True)
        if not reader.fieldnames:
            raise DomainError("La hoja de mínimos debe incluir encabezados")
        headers = [
            "_".join(normalize_search_text(header.strip()).replace("-", " ").split()) if header else ""
            for header in reader.fieldnames
        ]
        if len(set(headers)) != len(headers):
            raise DomainError("La hoja de mínimos contiene encabezados duplicados")
        reader.fieldnames = headers
        required = {"item_id", "codigo", "ubicacion", "stock_minimo_actual", "stock_minimo_nuevo"}
        if not required.issubset(headers):
            raise DomainError("La hoja debe incluir item_id, codigo, ubicacion, stock_minimo_actual y stock_minimo_nuevo")
        prepared = []
        seen_items = set()
        skipped = 0
        rows_seen = 0
        for row in reader:
            rows_seen += 1
            if rows_seen > 10_000:
                raise DomainError("La hoja admite un máximo de 10.000 filas")
            line_number = reader.line_num
            if None in row:
                raise DomainError(f"Fila {line_number}: hay más valores que columnas")
            values = {key: (value or "").strip() for key, value in row.items()}
            if not any(values.values()):
                continue
            target_raw = values.get("stock_minimo_nuevo", "")
            if not target_raw:
                skipped += 1
                continue
            item_id = parse_positive_id(values.get("item_id"))
            try:
                expected_minimum = int(values.get("stock_minimo_actual", ""))
                target_minimum = int(target_raw)
            except ValueError:
                raise DomainError(f"Fila {line_number}: los mínimos deben ser enteros no negativos")
            if not 0 <= expected_minimum <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: stock_minimo_actual no es válido")
            if not 0 <= target_minimum <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: stock_minimo_nuevo debe estar entre 0 y {MAX_SAFE_INTEGER}")
            if item_id in seen_items:
                raise DomainError(f"Fila {line_number}: el artículo {item_id} aparece más de una vez", 409)
            seen_items.add(item_id)
            prepared.append({
                "line_number": line_number,
                "item_id": item_id,
                "sku": values.get("codigo", ""),
                "location": values.get("ubicacion", ""),
                "expected_minimum": expected_minimum,
                "target_minimum": target_minimum,
            })
    except csv.Error as error:
        raise DomainError(f"CSV no válido: {error}")
    if not prepared:
        raise DomainError("No hay nuevos mínimos rellenados en la hoja")
    return prepared, skipped


def validate_minimum_stock_snapshot(db: sqlite3.Connection, row: dict) -> dict:
    item = item_or_404(db, row["item_id"])
    if item["archived_at"] is not None:
        raise DomainError(f"Fila {row['line_number']}: el artículo está archivado", 409)
    if not matches_csv_snapshot(item["sku"], row["sku"]):
        raise DomainError(f"Fila {row['line_number']}: el código cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    if not matches_csv_snapshot(item["location"], row["location"]):
        raise DomainError(f"Fila {row['line_number']}: la ubicación cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    if item["minimum_stock"] != row["expected_minimum"]:
        raise DomainError(f"Fila {row['line_number']}: el mínimo de {item['sku']} cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    return item


def preview_minimum_stock_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_minimum_stock_sheet(content)
    changes = 0
    no_change = 0
    sample = []
    for row in prepared:
        item = validate_minimum_stock_snapshot(db, row)
        changed = row["target_minimum"] != row["expected_minimum"]
        if changed:
            changes += 1
        else:
            no_change += 1
        if len(sample) < 10:
            sample.append({
                "item_id": item["id"],
                "sku": item["sku"],
                "name": item["name"],
                "location": item["location"],
                "current_minimum": row["expected_minimum"],
                "target_minimum": row["target_minimum"],
                "changed": changed,
            })
    return {
        "items_submitted": len(prepared),
        "changes_to_apply": changes,
        "no_change": no_change,
        "skipped_blank_minimums": skipped,
        "sample": sample,
    }


def import_minimum_stock_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_minimum_stock_sheet(content)
    changed = 0
    no_change = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        for row in prepared:
            item = validate_minimum_stock_snapshot(db, row)
            if row["target_minimum"] == item["minimum_stock"]:
                no_change += 1
                continue
            db.execute("UPDATE items SET minimum_stock=? WHERE id=?", (row["target_minimum"], row["item_id"]))
            changed += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "items_submitted": len(prepared),
        "minimums_updated": changed,
        "no_change": no_change,
        "skipped_blank_minimums": skipped,
    }


def prepare_location_sheet(content: str) -> tuple[list[dict], int]:
    try:
        content = content.lstrip("\ufeff")
        try:
            delimiter = csv.Sniffer().sniff(content[:4096], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter, strict=True)
        if not reader.fieldnames:
            raise DomainError("La hoja de ubicaciones debe incluir encabezados")
        headers = [
            "_".join(normalize_search_text(header.strip()).replace("-", " ").split()) if header else ""
            for header in reader.fieldnames
        ]
        if len(set(headers)) != len(headers):
            raise DomainError("La hoja de ubicaciones contiene encabezados duplicados")
        reader.fieldnames = headers
        required = {"item_id", "codigo", "ubicacion_actual", "ubicacion_nueva", "limpiar_ubicacion"}
        if not required.issubset(headers):
            raise DomainError("La hoja debe incluir item_id, codigo, ubicacion_actual, ubicacion_nueva y limpiar_ubicacion")
        prepared = []
        seen_items = set()
        skipped = 0
        rows_seen = 0
        for row in reader:
            rows_seen += 1
            if rows_seen > 10_000:
                raise DomainError("La hoja admite un máximo de 10.000 filas")
            line_number = reader.line_num
            if None in row:
                raise DomainError(f"Fila {line_number}: hay más valores que columnas")
            values = {key: (value or "").strip() for key, value in row.items()}
            if not any(values.values()):
                continue
            clear_raw = values.get("limpiar_ubicacion", "").casefold()
            if clear_raw not in {"", "true", "false", "1", "0", "si", "sí", "no"}:
                raise DomainError(f"Fila {line_number}: limpiar_ubicacion debe ser true o false")
            clear_location = clear_raw in {"true", "1", "si", "sí"}
            target_location = values.get("ubicacion_nueva", "")
            if clear_location and target_location:
                raise DomainError(f"Fila {line_number}: indica una ubicación nueva o marca limpiar_ubicacion, no ambas")
            if not target_location and not clear_location:
                skipped += 1
                continue
            if len(target_location) > 80:
                raise DomainError(f"Fila {line_number}: la ubicación nueva debe tener 80 caracteres como máximo")
            item_id = parse_positive_id(values.get("item_id"))
            if item_id in seen_items:
                raise DomainError(f"Fila {line_number}: el artículo {item_id} aparece más de una vez", 409)
            seen_items.add(item_id)
            prepared.append({
                "line_number": line_number,
                "item_id": item_id,
                "sku": values.get("codigo", ""),
                "expected_location": values.get("ubicacion_actual", ""),
                "target_location": target_location,
            })
    except csv.Error as error:
        raise DomainError(f"CSV no válido: {error}")
    if not prepared:
        raise DomainError("No hay cambios de ubicación rellenados en la hoja")
    return prepared, skipped


def validate_location_snapshot(db: sqlite3.Connection, row: dict) -> dict:
    item = item_or_404(db, row["item_id"])
    if item["archived_at"] is not None:
        raise DomainError(f"Fila {row['line_number']}: el artículo está archivado", 409)
    if not matches_csv_snapshot(item["sku"], row["sku"]):
        raise DomainError(f"Fila {row['line_number']}: el código cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    if not matches_csv_snapshot(item["location"], row["expected_location"]):
        raise DomainError(f"Fila {row['line_number']}: la ubicación cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    return item


def preview_location_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_location_sheet(content)
    changes = 0
    no_change = 0
    sample = []
    for row in prepared:
        item = validate_location_snapshot(db, row)
        changed = (row["target_location"] or None) != (item["location"] or None)
        changes += int(changed)
        no_change += int(not changed)
        if len(sample) < 10:
            sample.append({
                "sku": item["sku"],
                "name": item["name"],
                "current_location": item["location"],
                "target_location": row["target_location"],
                "changed": changed,
            })
    return {
        "items_submitted": len(prepared),
        "changes_to_apply": changes,
        "no_change": no_change,
        "skipped_blank_locations": skipped,
        "sample": sample,
    }


def import_location_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_location_sheet(content)
    changed = 0
    no_change = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        for row in prepared:
            item = validate_location_snapshot(db, row)
            target_location = row["target_location"] or None
            if target_location == (item["location"] or None):
                no_change += 1
                continue
            db.execute("UPDATE items SET location=? WHERE id=?", (target_location, row["item_id"]))
            changed += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "items_submitted": len(prepared),
        "locations_updated": changed,
        "no_change": no_change,
        "skipped_blank_locations": skipped,
    }


def prepare_crud_stock_sheet(content: str) -> tuple[list[dict], int]:
    try:
        content = content.lstrip("\ufeff")
        try:
            delimiter = csv.Sniffer().sniff(content[:4096], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter, strict=True)
        if not reader.fieldnames:
            raise DomainError("La hoja de stock CRUD debe incluir encabezados")
        headers = [
            "_".join(normalize_search_text(header.strip()).replace("-", " ").split()) if header else ""
            for header in reader.fieldnames
        ]
        if len(set(headers)) != len(headers):
            raise DomainError("La hoja de stock CRUD contiene encabezados duplicados")
        reader.fieldnames = headers
        required = {"item_id", "codigo", "ubicacion", "stock_crud_actual", "stock_crud_nuevo"}
        if not required.issubset(headers):
            raise DomainError("La hoja debe incluir item_id, codigo, ubicacion, stock_crud_actual y stock_crud_nuevo")
        prepared = []
        seen_items = set()
        skipped = 0
        rows_seen = 0
        for row in reader:
            rows_seen += 1
            if rows_seen > 10_000:
                raise DomainError("La hoja admite un máximo de 10.000 filas")
            line_number = reader.line_num
            if None in row:
                raise DomainError(f"Fila {line_number}: hay más valores que columnas")
            values = {key: (value or "").strip() for key, value in row.items()}
            if not any(values.values()):
                continue
            target_raw = values.get("stock_crud_nuevo", "")
            if not target_raw:
                skipped += 1
                continue
            item_id = parse_positive_id(values.get("item_id"))
            try:
                expected_stock = int(values.get("stock_crud_actual", ""))
                target_stock = int(target_raw)
            except ValueError:
                raise DomainError(f"Fila {line_number}: los stocks CRUD deben ser enteros no negativos")
            if not 0 <= expected_stock <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: stock_crud_actual no es válido")
            if not 0 <= target_stock <= MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {line_number}: stock_crud_nuevo debe estar entre 0 y {MAX_SAFE_INTEGER}")
            if item_id in seen_items:
                raise DomainError(f"Fila {line_number}: el artículo {item_id} aparece más de una vez", 409)
            seen_items.add(item_id)
            prepared.append({
                "line_number": line_number,
                "item_id": item_id,
                "sku": values.get("codigo", ""),
                "location": values.get("ubicacion", ""),
                "expected_stock": expected_stock,
                "target_stock": target_stock,
            })
    except csv.Error as error:
        raise DomainError(f"CSV no válido: {error}")
    if not prepared:
        raise DomainError("No hay nuevos stocks CRUD rellenados en la hoja")
    return prepared, skipped


def validate_crud_stock_snapshot(db: sqlite3.Connection, row: dict) -> dict:
    item = item_or_404(db, row["item_id"])
    if item["archived_at"] is not None:
        raise DomainError(f"Fila {row['line_number']}: el artículo está archivado", 409)
    if not matches_csv_snapshot(item["sku"], row["sku"]):
        raise DomainError(f"Fila {row['line_number']}: el código cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    if not matches_csv_snapshot(item["location"], row["location"]):
        raise DomainError(f"Fila {row['line_number']}: la ubicación cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    if item["crud_stock"] != row["expected_stock"]:
        raise DomainError(f"Fila {row['line_number']}: el stock CRUD de {item['sku']} cambió desde que se descargó la hoja. Descarga una nueva.", 409)
    return item


def preview_crud_stock_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_crud_stock_sheet(content)
    changes = 0
    no_change = 0
    sample = []
    for row in prepared:
        item = validate_crud_stock_snapshot(db, row)
        changed = row["target_stock"] != row["expected_stock"]
        changes += int(changed)
        no_change += int(not changed)
        if len(sample) < 10:
            sample.append({
                "sku": item["sku"],
                "name": item["name"],
                "location": item["location"],
                "current_stock": row["expected_stock"],
                "target_stock": row["target_stock"],
                "changed": changed,
            })
    return {
        "items_submitted": len(prepared),
        "changes_to_apply": changes,
        "no_change": no_change,
        "skipped_blank_stocks": skipped,
        "sample": sample,
    }


def import_crud_stock_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_crud_stock_sheet(content)
    changed = 0
    no_change = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        for row in prepared:
            item = validate_crud_stock_snapshot(db, row)
            if row["target_stock"] == item["crud_stock"]:
                no_change += 1
                continue
            db.execute("UPDATE items SET crud_stock=? WHERE id=?", (row["target_stock"], row["item_id"]))
            changed += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "items_submitted": len(prepared),
        "stocks_updated": changed,
        "no_change": no_change,
        "skipped_blank_stocks": skipped,
    }


def existing_count_event(db: sqlite3.Connection, row: dict, delta: int):
    existing = db.execute("SELECT * FROM stock_events WHERE event_id=?", (row["event_id"],)).fetchone()
    if existing is None:
        return None
    same_request = (
        existing["item_id"] == row["item_id"]
        and existing["event_type"] == "ADJUSTMENT"
        and existing["quantity"] == delta
        and existing["target_stock"] == row["target_stock"]
        and existing["reason"] == row["reason"]
    )
    if not same_request:
        raise DomainError("La clave de idempotencia ya se usó con otros datos", 409)
    return existing


def validate_count_snapshot(db: sqlite3.Connection, row: dict):
    item = item_or_404(db, row["item_id"])
    if item["archived_at"] is not None:
        raise DomainError(f"Fila {row['line_number']}: el artículo está archivado", 409)
    if not matches_csv_snapshot(item["sku"], row["sku"]):
        raise DomainError(f"Fila {row['line_number']}: el código del artículo cambió desde que se descargó la hoja. Descarga una nueva hoja.", 409)
    if not matches_csv_snapshot(item["location"], row["location"]):
        raise DomainError(f"Fila {row['line_number']}: la ubicación del artículo cambió desde que se descargó la hoja. Descarga una nueva hoja.", 409)
    projection = db.execute(
        "SELECT quantity, version FROM stock_projection WHERE item_id=?", (row["item_id"],)
    ).fetchone()
    current_stock = projection["quantity"] if projection else 0
    current_version = projection["version"] if projection else 0
    if current_version != row["expected_version"] or current_stock != row["expected_stock"]:
        raise DomainError(
            f"Fila {row['line_number']}: el stock de {item['sku']} cambió desde que se descargó la hoja. Descarga una nueva hoja y repite el recuento.",
            409,
        )
    return item, current_stock, current_version


def preview_count_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_count_sheet(content)
    adjustments = 0
    already_applied = 0
    no_change = 0
    total_adjustment = 0
    low_stock_after_count = 0
    units_to_restock_after = 0
    sample = []
    for row in prepared:
        item = item_or_404(db, row["item_id"])
        delta = row["target_stock"] - row["expected_stock"]
        existing = existing_count_event(db, row, delta)
        if existing:
            already_applied += 1
            continue
        _, current_stock, _ = validate_count_snapshot(db, row)
        delta = row["target_stock"] - current_stock
        if item["minimum_stock"] > 0 and row["target_stock"] < item["minimum_stock"]:
            low_stock_after_count += 1
            units_to_restock_after += item["minimum_stock"] - row["target_stock"]
        if delta:
            adjustments += 1
            total_adjustment += abs(delta)
        else:
            no_change += 1
        if len(sample) < 10:
            sample.append({
                "item_id": row["item_id"],
                "sku": item["sku"],
                "name": item["name"],
                "location": item["location"],
                "current_stock": current_stock,
                "target_stock": row["target_stock"],
                "minimum_stock": item["minimum_stock"],
                "low_stock_after": item["minimum_stock"] > 0 and row["target_stock"] < item["minimum_stock"],
                "units_to_restock": max(0, item["minimum_stock"] - row["target_stock"]),
                "difference": delta,
                "reason": row["reason"],
            })
    return {
        "counts_submitted": len(prepared),
        "adjustments_to_create": adjustments,
        "no_change": no_change,
        "already_applied": already_applied,
        "skipped_blank_counts": skipped,
        "absolute_adjustment_units": str(total_adjustment),
        "low_stock_after_count": low_stock_after_count,
        "units_to_restock_after": str(units_to_restock_after),
        "sample": sample,
    }


def import_count_sheet(db: sqlite3.Connection, content: str) -> dict:
    prepared, skipped = prepare_count_sheet(content)
    created = 0
    no_change = 0
    already_applied = 0
    absolute_adjustment_units = 0
    low_stock_after_count = 0
    units_to_restock_after = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        stamp = now()
        for row in prepared:
            delta_from_sheet = row["target_stock"] - row["expected_stock"]
            existing = existing_count_event(db, row, delta_from_sheet)
            if existing:
                already_applied += 1
                continue
            item, current_stock, current_version = validate_count_snapshot(db, row)
            delta = row["target_stock"] - current_stock
            if item["minimum_stock"] > 0 and row["target_stock"] < item["minimum_stock"]:
                low_stock_after_count += 1
                units_to_restock_after += item["minimum_stock"] - row["target_stock"]
            if not delta:
                no_change += 1
                continue
            if abs(delta) > MAX_SAFE_INTEGER:
                raise DomainError(f"Fila {row['line_number']}: la diferencia supera el máximo permitido")
            absolute_adjustment_units += abs(delta)
            next_version = current_version + 1
            db.execute(
                """INSERT INTO stock_events(event_id, item_id, version, schema_version, event_type, quantity,
                   target_stock, reason, occurred_at, item_sku, item_name, item_location)
                   VALUES (?, ?, ?, 1, 'ADJUSTMENT', ?, ?, ?, ?, ?, ?, ?)""",
                (row["event_id"], row["item_id"], next_version, delta, row["target_stock"], row["reason"],
                 stamp, item["sku"], item["name"], item["location"]),
            )
            db.execute(
                """INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(item_id) DO UPDATE SET quantity=excluded.quantity,
                       version=excluded.version, updated_at=excluded.updated_at""",
                (row["item_id"], row["target_stock"], next_version, stamp),
            )
            created += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "counts_submitted": len(prepared),
        "adjustments_created": created,
        "absolute_adjustment_units": str(absolute_adjustment_units),
        "low_stock_after_count": low_stock_after_count,
        "units_to_restock_after": str(units_to_restock_after),
        "no_change": no_change,
        "already_applied": already_applied,
        "skipped_blank_counts": skipped,
    }


def get_item(db: sqlite3.Connection, item_id: int) -> dict:
    row = db.execute(
        """SELECT i.id, i.sku, i.name, i.location, i.crud_stock, i.minimum_stock, i.archived_at, i.created_at,
                  COALESCE(p.quantity, 0) AS event_stock,
                  COALESCE(p.version, 0) AS version,
                  p.updated_at AS projection_updated_at,
                  (SELECT MAX(e.occurred_at) FROM stock_events e WHERE e.item_id=i.id) AS last_event_at
           FROM items i LEFT JOIN stock_projection p ON p.item_id = i.id
           WHERE i.id = ?""",
        (item_id,),
    ).fetchone()
    if row is None:
        raise DomainError("No existe ese artículo", 404)
    return dict(row)


def list_items(db: sqlite3.Connection, include_archived: bool = False) -> list[dict]:
    archived_filter = "" if include_archived else "WHERE i.archived_at IS NULL"
    rows = db.execute(
        f"""SELECT i.id, i.sku, i.name, i.location, i.crud_stock, i.minimum_stock, i.archived_at, i.created_at,
                  COALESCE(p.quantity, 0) AS event_stock,
                  COALESCE(p.version, 0) AS version,
                  p.updated_at AS projection_updated_at,
                  (SELECT MAX(e.occurred_at) FROM stock_events e WHERE e.item_id=i.id) AS last_event_at
           FROM items i LEFT JOIN stock_projection p ON p.item_id = i.id
           {archived_filter}
           ORDER BY i.name COLLATE NOCASE, i.id"""
    ).fetchall()
    return [dict(row) for row in rows]


def record_event(
    db: sqlite3.Connection,
    item_id: int,
    event_type: str,
    quantity: int,
    reason: str,
    event_id: str | None = None,
    expected_version: int | None = None,
    target_stock: int | None = None,
) -> tuple[dict, bool]:
    if not isinstance(event_type, str):
        raise DomainError("Tipo de movimiento no válido")
    if event_type not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
        raise DomainError("Tipo de movimiento no válido")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity == 0 or abs(quantity) > MAX_SAFE_INTEGER:
        raise DomainError(f"La cantidad debe ser un entero distinto de cero, de hasta {MAX_SAFE_INTEGER} unidades")
    if event_type in {"RECEIPT", "CONSUMPTION"} and quantity < 1:
        raise DomainError("La cantidad debe ser positiva")
    if not isinstance(reason, str):
        raise DomainError("El motivo debe ser texto")
    reason = reason.strip()
    if not reason or len(reason) > 240:
        raise DomainError("Indica un motivo de hasta 240 caracteres")
    event_id = normalize_event_id(event_id) or str(uuid.uuid4())

    db.execute("BEGIN IMMEDIATE")
    try:
        item = item_or_404(db, item_id)
        existing = db.execute("SELECT * FROM stock_events WHERE event_id = ?", (event_id,)).fetchone()
        if existing:
            same_request = (
                existing["item_id"] == item_id
                and existing["event_type"] == event_type
                and existing["quantity"] == quantity
                and existing["target_stock"] == target_stock
                and existing["reason"] == reason
            )
            if not same_request:
                raise DomainError("La clave de idempotencia ya se usó con otros datos", 409)
            db.commit()
            return dict(existing), False
        if item["archived_at"] is not None:
            raise DomainError("El artículo está archivado; restáuralo antes de registrar movimientos", 409)

        projection = db.execute(
            "SELECT quantity, version FROM stock_projection WHERE item_id = ?", (item_id,)
        ).fetchone()
        current = projection["quantity"] if projection else 0
        version = projection["version"] if projection else 0
        if expected_version is not None and expected_version != version:
            raise DomainError("El stock cambió desde que se cargó la pantalla; actualiza e inténtalo de nuevo", 409)

        delta = quantity if event_type in {"RECEIPT", "ADJUSTMENT"} else -quantity
        new_stock = current + delta
        if new_stock < 0:
            raise DomainError("El movimiento dejaría el stock por debajo de cero", 409)
        if new_stock > MAX_SAFE_INTEGER:
            raise DomainError(f"El movimiento superaría el máximo de {MAX_SAFE_INTEGER} unidades", 409)

        stamp = now()
        next_version = version + 1
        db.execute(
            """INSERT INTO stock_events(event_id, item_id, version, schema_version, event_type, quantity,
               target_stock, reason, occurred_at, item_sku, item_name, item_location)
               VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (event_id, item_id, next_version, event_type, quantity, target_stock, reason, stamp,
             item["sku"], item["name"], item["location"]),
        )
        db.execute(
            """INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET quantity=excluded.quantity,
                   version=excluded.version, updated_at=excluded.updated_at""",
            (item_id, new_stock, next_version, stamp),
        )
        row = db.execute("SELECT * FROM stock_events WHERE event_id = ?", (event_id,)).fetchone()
        db.commit()
        return dict(row), True
    except Exception:
        db.rollback()
        raise


def rebuild_projection(db: sqlite3.Connection, item_id: int | None = None) -> dict:
    db.execute("BEGIN IMMEDIATE")
    try:
        items = (
            [item_or_404(db, item_id)]
            if item_id is not None
            else db.execute("SELECT id FROM items ORDER BY id").fetchall()
        )
        stamp = now()
        for item in items:
            current = 0
            version = 0
            expected_version = 0
            events = db.execute(
                "SELECT event_type, quantity, version, target_stock FROM stock_events WHERE item_id = ? ORDER BY id",
                (item["id"],),
            ).fetchall()
            for event in events:
                expected_version += 1
                if event["event_type"] not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
                    raise DomainError(f"El historial del artículo {item['id']} contiene un tipo de movimiento no válido", 409)
                if not isinstance(event["quantity"], int) or not 0 < abs(event["quantity"]) <= MAX_SAFE_INTEGER:
                    raise DomainError(f"El historial del artículo {item['id']} contiene una cantidad no válida", 409)
                if event["event_type"] in {"RECEIPT", "CONSUMPTION"} and event["quantity"] < 1:
                    raise DomainError(f"El historial del artículo {item['id']} contiene una cantidad no positiva", 409)
                if not isinstance(event["version"], int) or not 1 <= event["version"] <= MAX_SAFE_INTEGER:
                    raise DomainError(f"El historial del artículo {item['id']} contiene una versión no válida", 409)
                if event["version"] != expected_version:
                    raise DomainError(f"El historial del artículo {item['id']} tiene versiones fuera de secuencia", 409)
                if event["event_type"] == "RECEIPT":
                    current += event["quantity"]
                elif event["event_type"] == "CONSUMPTION":
                    current -= event["quantity"]
                else:
                    current += event["quantity"]
                if current < 0:
                    raise DomainError(f"El historial del artículo {item['id']} produce stock negativo", 409)
                if current > MAX_SAFE_INTEGER:
                    raise DomainError(f"El historial del artículo {item['id']} supera el máximo de stock permitido", 409)
                if event["event_type"] == "ADJUSTMENT" and event["target_stock"] is not None:
                    target = event["target_stock"]
                    if not isinstance(target, int) or not 0 <= target <= MAX_SAFE_INTEGER or target != current:
                        raise DomainError(f"El ajuste del artículo {item['id']} no coincide con su stock objetivo", 409)
                version = event["version"]
            db.execute(
                """INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(item_id) DO UPDATE SET quantity=excluded.quantity,
                       version=excluded.version, updated_at=excluded.updated_at""",
                (item["id"], current, version, stamp),
            )
        db.commit()
        return {"rebuilt_items": len(items)}
    except Exception:
        db.rollback()
        raise


def seed_demo(db: sqlite3.Connection) -> dict:
    db.execute("BEGIN IMMEDIATE")
    if db.execute("SELECT COUNT(*) FROM items").fetchone()[0]:
        raise DomainError("Los datos de ejemplo solo se pueden cargar en un almacén vacío", 409)

    examples = [
        {
            "sku": "CAFE-01", "name": "Café en grano", "location": "A-01", "crud_stock": 11, "minimum_stock": 5,
            "events": [("RECEIPT", 20, "Compra inicial"),
                       ("CONSUMPTION", 5, "Consumo en cafetería"),
                       ("ADJUSTMENT_TO", 13, "Recuento físico")],
        },
        {
            "sku": "TAZA-01", "name": "Taza cerámica", "location": "B-03", "crud_stock": 9, "minimum_stock": 4,
            "events": [("RECEIPT", 12, "Compra inicial"),
                       ("CONSUMPTION", 3, "Rotura durante el uso")],
        },
        {
            "sku": "LECHE-01", "name": "Leche entera", "location": "C-02", "crud_stock": 4, "minimum_stock": 6,
            "events": [("RECEIPT", 10, "Compra inicial"),
                       ("CONSUMPTION", 6, "Consumo en cafetería")],
        },
    ]
    created_events = 0
    for example in examples:
        stamp = now()
        cursor = db.execute(
            "INSERT INTO items(sku, name, location, crud_stock, minimum_stock, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (example["sku"], example["name"], example["location"], example["crud_stock"], example["minimum_stock"], stamp),
        )
        item_id = cursor.lastrowid
        db.execute(
            "INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, 0, 0, ?)",
            (item_id, stamp),
        )
        stock = 0
        version = 0
        for event_type, amount, reason in example["events"]:
            if event_type == "ADJUSTMENT_TO":
                target_stock = amount
                quantity = target_stock - stock
                event_type = "ADJUSTMENT"
            else:
                target_stock = None
                quantity = amount
            delta = quantity if event_type in {"RECEIPT", "ADJUSTMENT"} else -quantity
            stock += delta
            version += 1
            stamp = now()
            db.execute(
                """INSERT INTO stock_events(event_id, item_id, version, schema_version, event_type, quantity,
                   target_stock, reason, occurred_at, item_sku, item_name, item_location)
                   VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), item_id, version, event_type, quantity, target_stock, reason, stamp,
                 example["sku"], example["name"], example["location"]),
            )
            db.execute(
                "UPDATE stock_projection SET quantity=?, version=?, updated_at=? WHERE item_id=?",
                (stock, version, stamp, item_id),
            )
            created_events += 1
    db.commit()
    return {"items_created": len(examples), "events_created": created_events}


def audit_value(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): audit_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [audit_value(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def audit_projection(db: sqlite3.Connection) -> dict:
    out_of_order_items = set()
    invalid_version_values = set()
    invalid_version_events: dict[int, dict[str, object]] = {}
    invalid_event_semantics: dict[int, dict[str, object]] = {}
    negative_balance_items = set()
    negative_balance_events: dict[int, dict[str, object]] = {}
    expected_versions: dict[int, int] = {}
    replayed_balances: dict[int, int] = {}
    for event in db.execute("SELECT item_id, event_id, version, event_type, quantity, target_stock FROM stock_events ORDER BY item_id, id"):
        expected = expected_versions.get(event["item_id"], 0) + 1
        if not isinstance(event["version"], int) or not 1 <= event["version"] <= MAX_SAFE_INTEGER:
            invalid_version_values.add(event["item_id"])
        if not isinstance(event["version"], int) or event["version"] != expected:
            out_of_order_items.add(event["item_id"])
            invalid_version_events.setdefault(event["item_id"], {
                "event_id": event["event_id"],
                "expected_version": expected,
                "actual_version": event["version"],
            })
        expected_versions[event["item_id"]] = expected
        quantity_valid = isinstance(event["quantity"], int)
        quantity = event["quantity"] if quantity_valid else 0
        delta = -quantity if event["event_type"] == "CONSUMPTION" else quantity
        replayed_balances[event["item_id"]] = replayed_balances.get(event["item_id"], 0) + delta
        event_problem = None
        if not quantity_valid:
            event_problem = "cantidad_no_entera"
        elif event["event_type"] not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
            event_problem = "tipo_desconocido"
        elif abs(quantity) > MAX_SAFE_INTEGER:
            event_problem = "cantidad_fuera_de_rango"
        elif event["event_type"] in {"RECEIPT", "CONSUMPTION"} and quantity <= 0:
            event_problem = "cantidad_no_positiva"
        elif replayed_balances[event["item_id"]] > MAX_SAFE_INTEGER:
            event_problem = "saldo_fuera_de_rango"
        elif event["event_type"] == "ADJUSTMENT" and event["target_stock"] is not None:
            target_stock = event["target_stock"]
            if not isinstance(target_stock, int):
                event_problem = "objetivo_no_entero"
            elif not 0 <= target_stock <= MAX_SAFE_INTEGER:
                event_problem = "objetivo_fuera_de_rango"
            elif target_stock != replayed_balances[event["item_id"]]:
                event_problem = "objetivo_no_coincide"
        if event_problem:
            invalid_event_semantics.setdefault(event["item_id"], {
                "event_id": event["event_id"],
                "reason": event_problem,
                "stock_after": replayed_balances[event["item_id"]],
                "target_stock": event["target_stock"],
            })
        if replayed_balances[event["item_id"]] < 0:
            negative_balance_items.add(event["item_id"])
            negative_balance_events.setdefault(event["item_id"], {
                "event_id": event["event_id"],
                "stock_after": replayed_balances[event["item_id"]],
                "version": event["version"],
            })
    rows = db.execute(
        """SELECT i.id AS item_id, i.sku, i.name,
                  p.quantity AS projected_stock, p.version AS projected_version,
                  COUNT(e.id) AS replayed_event_count,
                  COALESCE(MAX(e.version), 0) AS replayed_version,
                  COALESCE(MIN(e.version), 0) AS first_event_version,
                  COALESCE(MAX(e.version), 0) AS last_event_version
           FROM items i
           LEFT JOIN stock_projection p ON p.item_id=i.id
           LEFT JOIN stock_events e ON e.item_id=i.id
           GROUP BY i.id, i.sku, i.name, p.quantity, p.version
           ORDER BY i.id"""
    ).fetchall()
    mismatches = []
    for row in rows:
        replayed_stock = replayed_balances.get(row["item_id"], 0)
        missing_projection = row["projected_stock"] is None or row["projected_version"] is None
        version_sequence_valid = (
            row["replayed_event_count"] == 0
            or (
                row["first_event_version"] == 1
                and row["last_event_version"] == row["replayed_event_count"]
                and row["item_id"] not in out_of_order_items
            )
        )
        balance_sequence_valid = row["item_id"] not in negative_balance_items
        event_semantics_valid = row["item_id"] not in invalid_event_semantics
        projection_mismatch = (
            missing_projection
            or row["projected_stock"] != replayed_stock
            or row["projected_version"] != row["replayed_version"]
        )
        if (
            projection_mismatch
            or not version_sequence_valid
            or not balance_sequence_valid
            or not event_semantics_valid
        ):
            mismatches.append({
                "item_id": audit_value(row["item_id"]),
                "sku": audit_value(row["sku"]),
                "name": audit_value(row["name"]),
                "projected_stock": audit_value(row["projected_stock"]),
                "replayed_stock": replayed_stock,
                "projected_version": audit_value(row["projected_version"]),
                "replayed_version": audit_value(row["replayed_version"]),
                "replayed_event_count": audit_value(row["replayed_event_count"]),
                "first_event_version": audit_value(row["first_event_version"]),
                "last_event_version": audit_value(row["last_event_version"]),
                "version_sequence_valid": version_sequence_valid,
                "invalid_version_event": audit_value(invalid_version_events.get(row["item_id"])),
                "balance_sequence_valid": balance_sequence_valid,
                "event_semantics_valid": event_semantics_valid,
                "invalid_event_semantics": audit_value(invalid_event_semantics.get(row["item_id"])),
                "negative_balance_event": audit_value(negative_balance_events.get(row["item_id"])),
                "projection_mismatch": projection_mismatch,
                "missing_projection": missing_projection,
            })
    return {
        "consistent": not mismatches,
        "items_checked": len(rows),
        "mismatch_count": len(mismatches),
        "repairable": (
            not negative_balance_items
            and not invalid_event_semantics
            and not invalid_version_values
            and not out_of_order_items
            and any(item["projection_mismatch"] for item in mismatches)
        ),
        "mismatches": mismatches,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AlmacenMovimientos/1.0"

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        host_header = self.headers.get("Host")
        if host_header is None:
            if self.request_version == "HTTP/1.1":
                self.send_error(400, "Falta el encabezado Host")
                return False
            return True
        try:
            parsed_host = urlparse(f"//{host_header}")
            request_host = parsed_host.hostname
            request_port = parsed_host.port
        except ValueError:
            request_host = None
            request_port = None
            parsed_host = None
        if (
            not request_host
            or request_port not in {None, PORT}
            or parsed_host is None
            or parsed_host.username is not None
            or parsed_host.password is not None
            or parsed_host.path
            or parsed_host.query
            or parsed_host.fragment
        ):
            self.send_error(400, "El encabezado Host no es válido")
            return False
        if is_unspecified_host(HOST):
            return True
        allowed_hosts = {normalize_host(HOST)}
        if is_loopback_host(HOST):
            allowed_hosts.update({"localhost", "127.0.0.1", "::1"})
        if normalize_host(request_host) not in allowed_hosts:
            self.send_error(400, "El encabezado Host no coincide con el servidor")
            return False
        return True

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'; "
            "frame-ancestors 'none'; "
            "form-action 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'",
        )
        super().end_headers()

    def log_message(self, fmt: str, *args: object) -> None:
        message = fmt % args
        request_target = getattr(self, "path", "")
        if request_target and "?" in request_target:
            request_path = urlparse(request_target).path or "/"
            message = message.replace(request_target, request_path)
        message = "".join(
            character if unicodedata.category(character) != "Cc" else f"\\u{ord(character):04x}"
            for character in message
        )
        print(f"[{self.log_date_time_string()}] {message}")

    def send_json(self, status: int, value: object, headers: dict[str, str] | None = None) -> None:
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for name, header_value in (headers or {}).items():
            self.send_header(name, header_value)
        self.end_headers()
        self.wfile.write(payload)

    def send_csv(self, content: str, filename: str) -> None:
        payload = content.encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_attachment(self, payload: bytes, filename: str, content_type: str, checksum: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Checksum-SHA256", checksum)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def content_length(self) -> int:
        if self.headers.get("Transfer-Encoding") is not None:
            raise DomainError("El servidor no admite cuerpos con Transfer-Encoding")
        length_headers = self.headers.get_all("Content-Length", [])
        if len(length_headers) > 1:
            raise DomainError("El encabezado Content-Length no puede repetirse")
        raw_length = (length_headers[0] if length_headers else "0").strip()
        if not re.fullmatch(r"[0-9]+", raw_length):
            raise DomainError("El encabezado Content-Length no es válido")
        if len(raw_length) > 20:
            raise DomainError("La solicitud es demasiado grande", 413)
        return int(raw_length)

    def body_json(self) -> dict:
        length = self.content_length()
        if length > 64_000:
            raise DomainError("La solicitud es demasiado grande", 413)
        try:
            payload = self.rfile.read(length)
            if len(payload) != length:
                raise DomainError("El cuerpo JSON está incompleto")
            value = json.loads(payload or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise DomainError("El cuerpo debe contener JSON válido")
        if not isinstance(value, dict):
            raise DomainError("El cuerpo JSON debe ser un objeto")
        return value

    def body_csv(self, max_bytes: int = 1_000_000) -> str:
        length = self.content_length()
        if length < 1:
            raise DomainError("El archivo CSV está vacío")
        if length > max_bytes:
            raise DomainError(f"El CSV no puede superar {max_bytes // 1_000_000} MB", 413)
        try:
            payload = self.rfile.read(length)
            if len(payload) != length:
                raise DomainError("El archivo CSV está incompleto")
            return payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DomainError("El archivo debe ser CSV codificado en UTF-8")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/backup.sqlite":
            try:
                payload, filename, checksum = create_database_backup()
            except sqlite3.OperationalError as error:
                if is_database_busy(error):
                    send_database_busy(self)
                    return
                self.send_json(500, {"error": "No se pudo generar una copia de seguridad íntegra"})
                return
            except (sqlite3.Error, OSError):
                self.send_json(500, {"error": "No se pudo generar una copia de seguridad íntegra"})
                return
            self.send_attachment(payload, filename, "application/vnd.sqlite3", checksum)
            return
        if path == "/" or path in {"/app.js", "/styles.css", "/inventory.css", "/history.css", "/status.css", "/favicon.svg"}:
            name = "index.html" if path == "/" else path[1:]
            target = ROOT / "static" / name
            if not target.is_file():
                self.send_error(404)
                return
            payload = target.read_bytes()
            content_type = {
                ".html": "text/html",
                ".js": "text/javascript",
                ".css": "text/css",
                ".svg": "image/svg+xml",
            }[Path(name).suffix]
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return

        try:
            with connect() as db:
                if path == "/api/items/export.csv":
                    params = parse_qs(urlparse(self.path).query)
                    search_term = params.get("q", [""])[0].strip()
                    location_filter = params.get("location", [""])[0].strip()
                    location_missing = params.get("location_missing", ["false"])[0]
                    differences_only = params.get("differences_only", ["false"])[0]
                    low_stock_only = params.get("low_stock", ["false"])[0]
                    no_minimum_only = params.get("no_minimum", ["false"])[0]
                    zero_stock_only = params.get("zero_stock", ["false"])[0]
                    crud_zero_only = params.get("crud_zero", ["false"])[0]
                    no_movements_only = params.get("no_movements", ["false"])[0]
                    difference_direction = params.get("difference_direction", [""])[0]
                    archived_only = params.get("archived_only", ["false"])[0]
                    sort_order = params.get("sort", ["name"])[0]
                    if len(search_term) > 120:
                        raise DomainError("La búsqueda debe tener 120 caracteres como máximo")
                    if len(location_filter) > 80:
                        raise DomainError("La ubicación debe tener 80 caracteres como máximo")
                    if location_missing not in {"true", "false"}:
                        raise DomainError("location_missing debe ser true o false")
                    if differences_only not in {"true", "false"}:
                        raise DomainError("differences_only debe ser true o false")
                    if low_stock_only not in {"true", "false"}:
                        raise DomainError("low_stock debe ser true o false")
                    if no_minimum_only not in {"true", "false"}:
                        raise DomainError("no_minimum debe ser true o false")
                    if zero_stock_only not in {"true", "false"}:
                        raise DomainError("zero_stock debe ser true o false")
                    if crud_zero_only not in {"true", "false"}:
                        raise DomainError("crud_zero debe ser true o false")
                    if no_movements_only not in {"true", "false"}:
                        raise DomainError("no_movements debe ser true o false")
                    if difference_direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("difference_direction debe ser crud-more o events-more")
                    if archived_only not in {"true", "false"}:
                        raise DomainError("archived_only debe ser true o false")
                    order_by = {
                        "name": "normalize_search_text(i.name), i.id",
                        "sku": "i.sku COLLATE NOCASE, i.id",
                        "location": "CASE WHEN trim(COALESCE(i.location, '')) = '' THEN 1 ELSE 0 END, normalize_search_text(i.location), normalize_search_text(i.name), i.id",
                        "low-stock": "CASE WHEN i.minimum_stock > 0 AND COALESCE(p.quantity, 0) < i.minimum_stock THEN 0 ELSE 1 END, CASE WHEN i.minimum_stock > 0 AND COALESCE(p.quantity, 0) < i.minimum_stock THEN i.minimum_stock - COALESCE(p.quantity, 0) ELSE 0 END DESC, COALESCE(p.quantity, 0), normalize_search_text(i.name), i.id",
                        "stock-asc": "COALESCE(p.quantity, 0), normalize_search_text(i.name), i.id",
                        "stock-desc": "COALESCE(p.quantity, 0) DESC, normalize_search_text(i.name), i.id",
                        "crud-asc": "i.crud_stock, normalize_search_text(i.name), i.id",
                        "crud-desc": "i.crud_stock DESC, normalize_search_text(i.name), i.id",
                        "minimum-asc": "i.minimum_stock, normalize_search_text(i.name), i.id",
                        "minimum-desc": "i.minimum_stock DESC, normalize_search_text(i.name), i.id",
                        "crud-excess": "(i.crud_stock - COALESCE(p.quantity, 0)) DESC, normalize_search_text(i.name), i.id",
                        "events-excess": "(i.crud_stock - COALESCE(p.quantity, 0)), normalize_search_text(i.name), i.id",
                        "difference": "ABS(i.crud_stock - COALESCE(p.quantity, 0)) DESC, normalize_search_text(i.name), i.id",
                        "activity": "last_event_at DESC, normalize_search_text(i.name), i.id",
                        "archived": "i.archived_at DESC, normalize_search_text(i.name), i.id",
                    }.get(sort_order)
                    if order_by is None:
                        raise DomainError("sort debe ser name, sku, location, low-stock, stock-asc, stock-desc, crud-asc, crud-desc, minimum-asc, minimum-desc, crud-excess, events-excess, difference, activity o archived")
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos", "stock_minimo", "stock_bajo", "unidades_por_reponer", "archivado", "archivado_en_utc",
                        "diferencia_crud_menos_eventos", "version_eventos", "tiene_movimientos", "ultimo_movimiento_utc",
                    ])
                    query = """SELECT i.id, i.sku, i.name, i.location, i.crud_stock, i.archived_at,
                                  COALESCE(p.quantity, 0) AS event_stock,
                                  COALESCE(p.version, 0) AS version, i.minimum_stock,
                                  (SELECT MAX(e.occurred_at) FROM stock_events e WHERE e.item_id=i.id) AS last_event_at
                           FROM items i LEFT JOIN stock_projection p ON p.item_id=i.id
                           """
                    clauses = []
                    args: list[str] = []
                    if search_term:
                        clauses.append("(normalize_search_text(i.sku) LIKE ? ESCAPE '\\' OR normalize_search_text(i.name) LIKE ? ESCAPE '\\' OR normalize_search_text(i.location) LIKE ? ESCAPE '\\')")
                        pattern = like_contains(normalize_search_text(search_term))
                        args.extend((pattern, pattern, pattern))
                    if location_filter:
                        clauses.append("normalize_search_text(trim(i.location)) = ?")
                        args.append(normalize_search_text(location_filter))
                    if location_missing == "true":
                        clauses.append("trim(COALESCE(i.location, '')) = ''")
                    if differences_only == "true":
                        clauses.append("i.crud_stock != COALESCE(p.quantity, 0)")
                    if difference_direction == "crud-more":
                        clauses.append("i.crud_stock > COALESCE(p.quantity, 0)")
                    elif difference_direction == "events-more":
                        clauses.append("COALESCE(p.quantity, 0) > i.crud_stock")
                    if low_stock_only == "true":
                        clauses.append("i.minimum_stock > 0 AND COALESCE(p.quantity, 0) < i.minimum_stock")
                    if no_minimum_only == "true":
                        clauses.append("i.minimum_stock = 0")
                    if zero_stock_only == "true":
                        clauses.append("COALESCE(p.quantity, 0) = 0")
                    if crud_zero_only == "true":
                        clauses.append("i.crud_stock = 0")
                    if no_movements_only == "true":
                        clauses.append("NOT EXISTS (SELECT 1 FROM stock_events e WHERE e.item_id=i.id)")
                    clauses.append("i.archived_at IS NOT NULL" if archived_only == "true" else "i.archived_at IS NULL")
                    if clauses:
                        query += " WHERE " + " AND ".join(clauses)
                    query += " ORDER BY " + order_by
                    rows = db.execute(query, args)
                    for row in rows:
                        writer.writerow([
                            row["id"], spreadsheet_safe_text(row["sku"]),
                            spreadsheet_safe_text(row["name"]),
                            spreadsheet_safe_text(row["location"]),
                            row["crud_stock"], row["event_stock"],
                            row["minimum_stock"], row["minimum_stock"] > 0 and row["event_stock"] < row["minimum_stock"],
                            max(0, row["minimum_stock"] - row["event_stock"])
                            if row["minimum_stock"] > 0 and row["archived_at"] is None else 0,
                            row["archived_at"] is not None,
                            row["archived_at"] or "",
                            row["crud_stock"] - row["event_stock"], row["version"],
                            row["last_event_at"] is not None, row["last_event_at"] or "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("comparacion-almacen"))
                elif path == "/api/items/restock.csv":
                    restock_items = [
                        item for item in list_items(db)
                        if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]
                    ]
                    restock_items.sort(key=lambda item: (
                        -(item["minimum_stock"] - item["event_stock"]),
                        normalize_search_text(item["name"]),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_eventos", "stock_minimo", "unidades_por_reponer",
                    ])
                    for item in restock_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["name"]),
                            spreadsheet_safe_text(item["location"]), item["event_stock"], item["minimum_stock"],
                            item["minimum_stock"] - item["event_stock"],
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("lista-reposicion"))
                elif path == "/api/items/zero-stock.csv":
                    zero_stock_items = [item for item in list_items(db) if item["event_stock"] == 0]
                    zero_stock_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos",
                        "stock_minimo", "tiene_movimientos", "ultimo_movimiento_utc",
                    ])
                    for item in zero_stock_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["name"]),
                            spreadsheet_safe_text(item["location"]), item["crud_stock"], item["event_stock"],
                            item["minimum_stock"], item["last_event_at"] is not None, item["last_event_at"] or "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("lista-stock-cero"))
                elif path == "/api/items/crud-zero.csv":
                    crud_zero_items = [item for item in list_items(db) if item["crud_stock"] == 0]
                    crud_zero_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos",
                        "stock_minimo", "tiene_movimientos", "ultimo_movimiento_utc",
                    ])
                    for item in crud_zero_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["name"]),
                            spreadsheet_safe_text(item["location"]), item["crud_stock"], item["event_stock"],
                            item["minimum_stock"], item["last_event_at"] is not None, item["last_event_at"] or "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("lista-stock-crud-cero"))
                elif path == "/api/items/no-minimum.csv":
                    no_minimum_items = [item for item in list_items(db) if item["minimum_stock"] == 0]
                    no_minimum_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos",
                        "stock_minimo", "tiene_movimientos", "ultimo_movimiento_utc",
                    ])
                    for item in no_minimum_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["name"]),
                            spreadsheet_safe_text(item["location"]), item["crud_stock"], item["event_stock"],
                            item["minimum_stock"], item["last_event_at"] is not None, item["last_event_at"] or "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("lista-sin-minimo"))
                elif path == "/api/items/differences.csv":
                    params = parse_qs(urlparse(self.path).query)
                    direction = params.get("direction", [""])[0]
                    if direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("direction debe ser crud-more o events-more")
                    different_items = [
                        item for item in list_items(db)
                        if item["crud_stock"] != item["event_stock"]
                        and (not direction or (direction == "crud-more" and item["crud_stock"] > item["event_stock"]) or (direction == "events-more" and item["event_stock"] > item["crud_stock"]))
                    ]
                    different_items.sort(key=lambda item: (
                        -abs(item["crud_stock"] - item["event_stock"]),
                        normalize_search_text(item["name"]),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "item_id", "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos",
                        "diferencia_crud_menos_eventos", "unidades_por_conciliar", "version_eventos",
                    ])
                    for item in different_items:
                        difference = item["crud_stock"] - item["event_stock"]
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["name"]),
                            spreadsheet_safe_text(item["location"]), item["crud_stock"], item["event_stock"],
                            difference, abs(difference), item["version"],
                        ])
                    filename = {
                        "crud-more": "lista-conciliacion-crud-mayor",
                        "events-more": "lista-conciliacion-eventos-mayor",
                    }.get(direction, "lista-conciliacion")
                    self.send_csv(output.getvalue(), csv_snapshot_filename(filename))
                elif path == "/api/locations/export.csv":
                    params = parse_qs(urlparse(self.path).query)
                    sort_order = params.get("sort", ["location"])[0]
                    sort_metric = {
                        "location": None,
                        "items": "items",
                        "crud": "crud_stock",
                        "stock": "event_stock",
                        "zero-stock": "zero_stock_items",
                        "crud-zero": "crud_zero_items",
                        "minimum": "minimum_stock",
                        "no-minimum": "no_minimum_items",
                        "restock": "restock_units",
                        "differences": "difference_units",
                    }.get(sort_order, "invalid")
                    if sort_metric == "invalid":
                        raise DomainError("sort debe ser location, items, crud, stock, zero-stock, crud-zero, minimum, no-minimum, restock o differences")
                    location_totals = {}
                    for item in list_items(db):
                        label = (item["location"] or "").strip()
                        key = normalize_search_text(label)
                        if key not in location_totals:
                            location_totals[key] = {
                                "label": label or "Sin ubicación",
                                "items": 0,
                                "crud_stock": 0,
                                "event_stock": 0,
                                "zero_stock_items": 0,
                                "crud_zero_items": 0,
                                "minimum_stock": 0,
                                "no_minimum_items": 0,
                                "different_items": 0,
                                "difference_units": 0,
                                "low_stock_items": 0,
                                "restock_units": 0,
                            }
                        totals = location_totals[key]
                        totals["items"] += 1
                        totals["crud_stock"] += item["crud_stock"]
                        totals["event_stock"] += item["event_stock"]
                        if item["event_stock"] == 0:
                            totals["zero_stock_items"] += 1
                        if item["crud_stock"] == 0:
                            totals["crud_zero_items"] += 1
                        totals["minimum_stock"] += item["minimum_stock"]
                        if item["minimum_stock"] == 0:
                            totals["no_minimum_items"] += 1
                        difference = item["crud_stock"] - item["event_stock"]
                        if difference:
                            totals["different_items"] += 1
                            totals["difference_units"] += abs(difference)
                        if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]:
                            totals["low_stock_items"] += 1
                            totals["restock_units"] += item["minimum_stock"] - item["event_stock"]
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "ubicacion", "articulos", "stock_crud_total", "stock_eventos_total", "articulos_stock_cero", "articulos_crud_cero", "stock_minimo_total", "articulos_sin_minimo",
                        "diferencia_neta_crud_menos_eventos", "articulos_con_diferencia",
                        "unidades_por_conciliar", "articulos_stock_bajo", "unidades_por_reponer",
                    ])
                    def location_sort_key(entry):
                        key, totals = entry
                        if sort_metric is None:
                            return (not key, key)
                        return (-totals[sort_metric], not key, key)

                    for key, totals in sorted(location_totals.items(), key=location_sort_key):
                        writer.writerow([
                            spreadsheet_safe_text(totals["label"]), totals["items"], totals["crud_stock"],
                            totals["event_stock"], totals["zero_stock_items"], totals["crud_zero_items"], totals["minimum_stock"], totals["no_minimum_items"],
                            totals["crud_stock"] - totals["event_stock"],
                            totals["different_items"], totals["difference_units"],
                            totals["low_stock_items"], totals["restock_units"],
                        ])
                    all_items = sum(totals["items"] for totals in location_totals.values())
                    all_crud_stock = sum(totals["crud_stock"] for totals in location_totals.values())
                    all_event_stock = sum(totals["event_stock"] for totals in location_totals.values())
                    all_minimum_stock = sum(totals["minimum_stock"] for totals in location_totals.values())
                    writer.writerow([
                        "TOTAL ACTIVO", all_items, all_crud_stock, all_event_stock,
                        sum(totals["zero_stock_items"] for totals in location_totals.values()),
                        sum(totals["crud_zero_items"] for totals in location_totals.values()), all_minimum_stock,
                        sum(totals["no_minimum_items"] for totals in location_totals.values()),
                        all_crud_stock - all_event_stock,
                        sum(totals["different_items"] for totals in location_totals.values()),
                        sum(totals["difference_units"] for totals in location_totals.values()),
                        sum(totals["low_stock_items"] for totals in location_totals.values()),
                        sum(totals["restock_units"] for totals in location_totals.values()),
                    ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("resumen-ubicaciones"))
                elif path == "/api/items/count-sheet.csv":
                    params = parse_qs(urlparse(self.path).query)
                    search_term = params.get("q", [""])[0].strip()
                    location_filter = params.get("location", [""])[0].strip()
                    location_missing = params.get("location_missing", ["false"])[0]
                    differences_only = params.get("differences_only", ["false"])[0]
                    low_stock_only = params.get("low_stock", ["false"])[0]
                    no_minimum_only = params.get("no_minimum", ["false"])[0]
                    zero_stock_only = params.get("zero_stock", ["false"])[0]
                    no_movements_only = params.get("no_movements", ["false"])[0]
                    difference_direction = params.get("difference_direction", [""])[0]
                    crud_zero_only = params.get("crud_zero", ["false"])[0]
                    if len(search_term) > 120:
                        raise DomainError("La búsqueda debe tener 120 caracteres como máximo")
                    if len(location_filter) > 80:
                        raise DomainError("La ubicación debe tener 80 caracteres como máximo")
                    boolean_filters = {
                        "location_missing": location_missing,
                        "differences_only": differences_only,
                        "low_stock": low_stock_only,
                        "no_minimum": no_minimum_only,
                        "zero_stock": zero_stock_only,
                        "crud_zero": crud_zero_only,
                        "no_movements": no_movements_only,
                    }
                    invalid_filter = next((name for name, value in boolean_filters.items() if value not in {"true", "false"}), None)
                    if invalid_filter:
                        raise DomainError(f"{invalid_filter} debe ser true o false")
                    if difference_direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("difference_direction debe ser crud-more o events-more")
                    count_items = list_items(db)
                    if search_term:
                        normalized_search = normalize_search_text(search_term)
                        count_items = [
                            item for item in count_items
                            if normalized_search in normalize_search_text(
                                f"{item['name']} {item['sku']} {item['location'] or ''}"
                            )
                        ]
                    if location_filter:
                        normalized_location = normalize_search_text(location_filter)
                        count_items = [
                            item for item in count_items
                            if normalize_search_text((item["location"] or "").strip()) == normalized_location
                        ]
                    if location_missing == "true":
                        count_items = [item for item in count_items if not (item["location"] or "").strip()]
                    if differences_only == "true":
                        count_items = [item for item in count_items if item["crud_stock"] != item["event_stock"]]
                    if difference_direction == "crud-more":
                        count_items = [item for item in count_items if item["crud_stock"] > item["event_stock"]]
                    elif difference_direction == "events-more":
                        count_items = [item for item in count_items if item["event_stock"] > item["crud_stock"]]
                    if low_stock_only == "true":
                        count_items = [
                            item for item in count_items
                            if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]
                        ]
                    if no_minimum_only == "true":
                        count_items = [item for item in count_items if item["minimum_stock"] == 0]
                    if zero_stock_only == "true":
                        count_items = [item for item in count_items if item["event_stock"] == 0]
                    if crud_zero_only == "true":
                        count_items = [item for item in count_items if item["crud_stock"] == 0]
                    if no_movements_only == "true":
                        count_items = [item for item in count_items if not item["last_event_at"]]
                    if len(count_items) > 10_000:
                        raise DomainError("La hoja admite hasta 10.000 artículos. Ajusta la búsqueda, ubicación o filtros y descarga varias hojas.")
                    count_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "event_id", "item_id", "codigo", "articulo", "ubicacion", "version_eventos",
                        "stock_eventos_actual", "stock_minimo", "recuento_fisico", "observaciones",
                    ])
                    for item in count_items:
                        writer.writerow([
                            str(uuid.uuid4()), item["id"], spreadsheet_safe_text(item["sku"]),
                            spreadsheet_safe_text(item["name"]), spreadsheet_safe_text(item["location"]),
                            item["version"], item["event_stock"], item["minimum_stock"], "", "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("hoja-recuento-fisico"))
                elif path == "/api/items/minimum-stock-sheet.csv":
                    params = parse_qs(urlparse(self.path).query)
                    search_term = params.get("q", [""])[0].strip()
                    location_filter = params.get("location", [""])[0].strip()
                    location_missing = params.get("location_missing", ["false"])[0]
                    differences_only = params.get("differences_only", ["false"])[0]
                    low_stock_only = params.get("low_stock", ["false"])[0]
                    no_minimum_only = params.get("no_minimum", ["false"])[0]
                    zero_stock_only = params.get("zero_stock", ["false"])[0]
                    no_movements_only = params.get("no_movements", ["false"])[0]
                    difference_direction = params.get("difference_direction", [""])[0]
                    crud_zero_only = params.get("crud_zero", ["false"])[0]
                    if len(search_term) > 120:
                        raise DomainError("La búsqueda debe tener 120 caracteres como máximo")
                    if len(location_filter) > 80:
                        raise DomainError("La ubicación debe tener 80 caracteres como máximo")
                    boolean_filters = {
                        "location_missing": location_missing,
                        "differences_only": differences_only,
                        "low_stock": low_stock_only,
                        "no_minimum": no_minimum_only,
                        "zero_stock": zero_stock_only,
                        "crud_zero": crud_zero_only,
                        "no_movements": no_movements_only,
                    }
                    invalid_filter = next((name for name, value in boolean_filters.items() if value not in {"true", "false"}), None)
                    if invalid_filter:
                        raise DomainError(f"{invalid_filter} debe ser true o false")
                    if difference_direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("difference_direction debe ser crud-more o events-more")
                    minimum_items = list_items(db)
                    if search_term:
                        normalized_search = normalize_search_text(search_term)
                        minimum_items = [
                            item for item in minimum_items
                            if normalized_search in normalize_search_text(
                                f"{item['name']} {item['sku']} {item['location'] or ''}"
                            )
                        ]
                    if location_filter:
                        normalized_location = normalize_search_text(location_filter)
                        minimum_items = [
                            item for item in minimum_items
                            if normalize_search_text((item["location"] or "").strip()) == normalized_location
                        ]
                    if location_missing == "true":
                        minimum_items = [item for item in minimum_items if not (item["location"] or "").strip()]
                    if differences_only == "true":
                        minimum_items = [item for item in minimum_items if item["crud_stock"] != item["event_stock"]]
                    if difference_direction == "crud-more":
                        minimum_items = [item for item in minimum_items if item["crud_stock"] > item["event_stock"]]
                    elif difference_direction == "events-more":
                        minimum_items = [item for item in minimum_items if item["event_stock"] > item["crud_stock"]]
                    if low_stock_only == "true":
                        minimum_items = [
                            item for item in minimum_items
                            if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]
                        ]
                    if no_minimum_only == "true":
                        minimum_items = [item for item in minimum_items if item["minimum_stock"] == 0]
                    if zero_stock_only == "true":
                        minimum_items = [item for item in minimum_items if item["event_stock"] == 0]
                    if crud_zero_only == "true":
                        minimum_items = [item for item in minimum_items if item["crud_stock"] == 0]
                    if no_movements_only == "true":
                        minimum_items = [item for item in minimum_items if not item["last_event_at"]]
                    if len(minimum_items) > 10_000:
                        raise DomainError("La hoja de mínimos admite hasta 10.000 artículos. Ajusta la búsqueda, ubicación o filtros y descarga varias hojas.")
                    minimum_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow(["item_id", "codigo", "ubicacion", "stock_minimo_actual", "stock_minimo_nuevo"])
                    for item in minimum_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["location"]),
                            item["minimum_stock"], "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("hoja-minimos"))
                elif path == "/api/items/location-sheet.csv":
                    params = parse_qs(urlparse(self.path).query)
                    search_term = params.get("q", [""])[0].strip()
                    location_filter = params.get("location", [""])[0].strip()
                    location_missing = params.get("location_missing", ["false"])[0]
                    differences_only = params.get("differences_only", ["false"])[0]
                    low_stock_only = params.get("low_stock", ["false"])[0]
                    no_minimum_only = params.get("no_minimum", ["false"])[0]
                    zero_stock_only = params.get("zero_stock", ["false"])[0]
                    no_movements_only = params.get("no_movements", ["false"])[0]
                    difference_direction = params.get("difference_direction", [""])[0]
                    crud_zero_only = params.get("crud_zero", ["false"])[0]
                    if len(search_term) > 120 or len(location_filter) > 80:
                        raise DomainError("La búsqueda o ubicación supera la longitud permitida")
                    boolean_filters = {
                        "location_missing": location_missing,
                        "differences_only": differences_only,
                        "low_stock": low_stock_only,
                        "no_minimum": no_minimum_only,
                        "zero_stock": zero_stock_only,
                        "crud_zero": crud_zero_only,
                        "no_movements": no_movements_only,
                    }
                    invalid_filter = next((name for name, value in boolean_filters.items() if value not in {"true", "false"}), None)
                    if invalid_filter:
                        raise DomainError(f"{invalid_filter} debe ser true o false")
                    if difference_direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("difference_direction debe ser crud-more o events-more")
                    location_items = list_items(db)
                    if search_term:
                        normalized_search = normalize_search_text(search_term)
                        location_items = [
                            item for item in location_items
                            if normalized_search in normalize_search_text(
                                f"{item['name']} {item['sku']} {item['location'] or ''}"
                            )
                        ]
                    if location_filter:
                        normalized_location = normalize_search_text(location_filter)
                        location_items = [
                            item for item in location_items
                            if normalize_search_text((item["location"] or "").strip()) == normalized_location
                        ]
                    if location_missing == "true":
                        location_items = [item for item in location_items if not (item["location"] or "").strip()]
                    if differences_only == "true":
                        location_items = [item for item in location_items if item["crud_stock"] != item["event_stock"]]
                    if difference_direction == "crud-more":
                        location_items = [item for item in location_items if item["crud_stock"] > item["event_stock"]]
                    elif difference_direction == "events-more":
                        location_items = [item for item in location_items if item["event_stock"] > item["crud_stock"]]
                    if low_stock_only == "true":
                        location_items = [
                            item for item in location_items
                            if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]
                        ]
                    if no_minimum_only == "true":
                        location_items = [item for item in location_items if item["minimum_stock"] == 0]
                    if zero_stock_only == "true":
                        location_items = [item for item in location_items if item["event_stock"] == 0]
                    if crud_zero_only == "true":
                        location_items = [item for item in location_items if item["crud_stock"] == 0]
                    if no_movements_only == "true":
                        location_items = [item for item in location_items if not item["last_event_at"]]
                    if len(location_items) > 10_000:
                        raise DomainError("La hoja de ubicaciones admite hasta 10.000 artículos. Ajusta la búsqueda, ubicación o filtros y descarga varias hojas.")
                    location_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow(["item_id", "codigo", "ubicacion_actual", "ubicacion_nueva", "limpiar_ubicacion"])
                    for item in location_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]),
                            spreadsheet_safe_text(item["location"]), "", "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("hoja-ubicaciones"))
                elif path == "/api/items/crud-stock-sheet.csv":
                    params = parse_qs(urlparse(self.path).query)
                    search_term = params.get("q", [""])[0].strip()
                    location_filter = params.get("location", [""])[0].strip()
                    location_missing = params.get("location_missing", ["false"])[0]
                    differences_only = params.get("differences_only", ["false"])[0]
                    low_stock_only = params.get("low_stock", ["false"])[0]
                    no_minimum_only = params.get("no_minimum", ["false"])[0]
                    zero_stock_only = params.get("zero_stock", ["false"])[0]
                    no_movements_only = params.get("no_movements", ["false"])[0]
                    difference_direction = params.get("difference_direction", [""])[0]
                    crud_zero_only = params.get("crud_zero", ["false"])[0]
                    if len(search_term) > 120 or len(location_filter) > 80:
                        raise DomainError("La búsqueda o ubicación supera la longitud permitida")
                    boolean_filters = {
                        "location_missing": location_missing,
                        "differences_only": differences_only,
                        "low_stock": low_stock_only,
                        "no_minimum": no_minimum_only,
                        "zero_stock": zero_stock_only,
                        "crud_zero": crud_zero_only,
                        "no_movements": no_movements_only,
                    }
                    invalid_filter = next((name for name, value in boolean_filters.items() if value not in {"true", "false"}), None)
                    if invalid_filter:
                        raise DomainError(f"{invalid_filter} debe ser true o false")
                    if difference_direction not in {"", "crud-more", "events-more"}:
                        raise DomainError("difference_direction debe ser crud-more o events-more")
                    crud_items = list_items(db)
                    if search_term:
                        normalized_search = normalize_search_text(search_term)
                        crud_items = [
                            item for item in crud_items
                            if normalized_search in normalize_search_text(
                                f"{item['name']} {item['sku']} {item['location'] or ''}"
                            )
                        ]
                    if location_filter:
                        normalized_location = normalize_search_text(location_filter)
                        crud_items = [
                            item for item in crud_items
                            if normalize_search_text((item["location"] or "").strip()) == normalized_location
                        ]
                    if location_missing == "true":
                        crud_items = [item for item in crud_items if not (item["location"] or "").strip()]
                    if differences_only == "true":
                        crud_items = [item for item in crud_items if item["crud_stock"] != item["event_stock"]]
                    if difference_direction == "crud-more":
                        crud_items = [item for item in crud_items if item["crud_stock"] > item["event_stock"]]
                    elif difference_direction == "events-more":
                        crud_items = [item for item in crud_items if item["event_stock"] > item["crud_stock"]]
                    if low_stock_only == "true":
                        crud_items = [
                            item for item in crud_items
                            if item["minimum_stock"] > 0 and item["event_stock"] < item["minimum_stock"]
                        ]
                    if no_minimum_only == "true":
                        crud_items = [item for item in crud_items if item["minimum_stock"] == 0]
                    if zero_stock_only == "true":
                        crud_items = [item for item in crud_items if item["event_stock"] == 0]
                    if crud_zero_only == "true":
                        crud_items = [item for item in crud_items if item["crud_stock"] == 0]
                    if no_movements_only == "true":
                        crud_items = [item for item in crud_items if not item["last_event_at"]]
                    if len(crud_items) > 10_000:
                        raise DomainError("La hoja de stock CRUD admite hasta 10.000 artículos. Ajusta la búsqueda, ubicación o filtros y descarga varias hojas.")
                    crud_items.sort(key=lambda item: (
                        not normalize_search_text((item["location"] or "").strip()),
                        normalize_search_text((item["location"] or "").strip()),
                        item["sku"].casefold(),
                        item["id"],
                    ))
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow(["item_id", "codigo", "ubicacion", "stock_crud_actual", "stock_crud_nuevo"])
                    for item in crud_items:
                        writer.writerow([
                            item["id"], spreadsheet_safe_text(item["sku"]), spreadsheet_safe_text(item["location"]),
                            item["crud_stock"], "",
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("hoja-stock-crud"))
                elif path == "/api/items/template.csv":
                    output = io.StringIO(newline="")
                    csv.writer(output).writerow([
                        "codigo", "articulo", "ubicacion", "stock_crud", "stock_eventos", "stock_minimo",
                        "motivo_stock_inicial",
                    ])
                    self.send_csv(output.getvalue(), "plantilla-articulos.csv")
                elif path == "/api/events/export.csv":
                    params = parse_qs(urlparse(self.path).query)
                    item_id = parse_positive_id(params["item_id"][0]) if params.get("item_id") else None
                    event_type = params.get("type", [None])[0]
                    direction = params.get("direction", [None])[0]
                    search_term = params.get("q", [""])[0].strip()
                    from_date = parse_date_filter(params, "from")
                    to_date = parse_date_filter(params, "to")
                    if from_date and to_date and from_date > to_date:
                        raise DomainError("from no puede ser posterior a to")
                    if len(search_term) > 120:
                        raise DomainError("La búsqueda debe tener 120 caracteres como máximo")
                    if event_type is not None and event_type not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
                        raise DomainError("Tipo de movimiento no válido")
                    if direction not in {None, "in", "out"}:
                        raise DomainError("direction debe ser in o out")
                    query = """SELECT e.*, e.item_sku AS sku, e.item_name AS item_name,
                                      e.item_location AS location FROM stock_events e"""
                    clauses = []
                    args: list[int | str] = []
                    if item_id is not None:
                        clauses.append("e.item_id = ?")
                        args.append(item_id)
                    if clauses:
                        query += " WHERE " + " AND ".join(clauses)
                    query += " ORDER BY e.id"
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "event_id", "fecha_utc", "item_id", "codigo", "articulo", "ubicacion_registrada", "version", "schema_version",
                        "tipo", "cantidad", "variacion_stock", "saldo_anterior",
                        "saldo_posterior", "stock_objetivo", "motivo",
                    ])
                    replayed_balances: dict[int, int] = {}
                    for row in db.execute(query, args):
                        delta = row["quantity"] if row["event_type"] != "CONSUMPTION" else -row["quantity"]
                        stock_before = replayed_balances.get(row["item_id"], 0)
                        stock_after = stock_before + delta
                        replayed_balances[row["item_id"]] = stock_after
                        if (direction == "in" and delta <= 0) or (direction == "out" and delta >= 0):
                            continue
                        if event_type is not None and row["event_type"] != event_type:
                            continue
                        if search_term and not any(
                            normalize_search_text(search_term) in normalize_search_text(value)
                            for value in (row["event_id"], row["event_type"], row["sku"], row["item_name"], row["location"], row["reason"])
                        ):
                            continue
                        event_date = row["occurred_at"][:10]
                        if from_date and event_date < from_date:
                            continue
                        if to_date and event_date > to_date:
                            continue
                        writer.writerow([
                            row["event_id"], row["occurred_at"], row["item_id"], spreadsheet_safe_text(row["sku"]),
                            spreadsheet_safe_text(row["item_name"]), spreadsheet_safe_text(row["location"]),
                            row["version"], row["schema_version"], row["event_type"], row["quantity"], delta,
                            stock_before, stock_after,
                            "" if row["target_stock"] is None else row["target_stock"],
                            spreadsheet_safe_text(row["reason"]),
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("almacen-movimientos"))
                elif path == "/api/health":
                    self.send_json(200, {"status": "ok"})
                elif path == "/api/projection/status":
                    self.send_json(200, audit_projection(db))
                elif path == "/api/projection/export.csv":
                    audit = audit_projection(db)
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "estado_auditoria", "articulos_comprobados", "incidencias", "proyeccion_reconstruible",
                        "item_id", "codigo", "articulo",
                        "stock_proyectado", "stock_reproducido", "version_proyectada", "version_reproducida",
                        "eventos_reproducidos", "primera_version_evento", "ultima_version_evento",
                        "secuencia_valida", "primer_evento_version_incorrecta", "version_esperada_en_evento",
                        "version_observada_en_evento", "eventos_validos", "primer_evento_invalido",
                        "motivo_evento_invalido", "saldo_reproducido_evento_invalido", "objetivo_evento_invalido",
                        "saldo_historial_no_negativo", "primer_evento_saldo_negativo",
                        "saldo_tras_primer_negativo", "version_evento_saldo_negativo",
                        "proyeccion_coincide", "proyeccion_ausente",
                    ])
                    status = "consistente" if audit["consistent"] else "inconsistente"
                    rows = audit["mismatches"] or [None]
                    for mismatch in rows:
                        writer.writerow([
                            status, audit["items_checked"], audit["mismatch_count"], audit["repairable"],
                            "" if mismatch is None else mismatch["item_id"],
                            "" if mismatch is None else spreadsheet_safe_text(mismatch["sku"]),
                            "" if mismatch is None else spreadsheet_safe_text(mismatch["name"]),
                            "" if mismatch is None else mismatch["projected_stock"],
                            "" if mismatch is None else mismatch["replayed_stock"],
                            "" if mismatch is None else mismatch["projected_version"],
                            "" if mismatch is None else mismatch["replayed_version"],
                            "" if mismatch is None else mismatch["replayed_event_count"],
                            "" if mismatch is None else mismatch["first_event_version"],
                            "" if mismatch is None else mismatch["last_event_version"],
                            "" if mismatch is None else mismatch["version_sequence_valid"],
                            "" if mismatch is None or mismatch["invalid_version_event"] is None else mismatch["invalid_version_event"]["event_id"],
                            "" if mismatch is None or mismatch["invalid_version_event"] is None else mismatch["invalid_version_event"]["expected_version"],
                            "" if mismatch is None or mismatch["invalid_version_event"] is None else mismatch["invalid_version_event"]["actual_version"],
                            "" if mismatch is None else mismatch["event_semantics_valid"],
                            "" if mismatch is None or mismatch["invalid_event_semantics"] is None else mismatch["invalid_event_semantics"]["event_id"],
                            "" if mismatch is None or mismatch["invalid_event_semantics"] is None else mismatch["invalid_event_semantics"]["reason"],
                            "" if mismatch is None or mismatch["invalid_event_semantics"] is None else mismatch["invalid_event_semantics"]["stock_after"],
                            "" if mismatch is None or mismatch["invalid_event_semantics"] is None else mismatch["invalid_event_semantics"]["target_stock"] if mismatch["invalid_event_semantics"]["target_stock"] is not None else "",
                            "" if mismatch is None else mismatch["balance_sequence_valid"],
                            "" if mismatch is None or mismatch["negative_balance_event"] is None else mismatch["negative_balance_event"]["event_id"],
                            "" if mismatch is None or mismatch["negative_balance_event"] is None else mismatch["negative_balance_event"]["stock_after"],
                            "" if mismatch is None or mismatch["negative_balance_event"] is None else mismatch["negative_balance_event"]["version"],
                            "" if mismatch is None else not mismatch["projection_mismatch"],
                            "" if mismatch is None else mismatch["missing_projection"],
                        ])
                    self.send_csv(output.getvalue(), csv_snapshot_filename("auditoria-proyeccion"))
                elif path == "/api/items":
                    params = parse_qs(urlparse(self.path).query)
                    include_archived = params.get("include_archived", ["false"])[0]
                    if include_archived not in {"true", "false"}:
                        raise DomainError("include_archived debe ser true o false")
                    self.send_json(200, {"items": list_items(db, include_archived == "true")})
                elif re.fullmatch(r"/api/events/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", path):
                    event_id = str(uuid.UUID(path.rsplit("/", 1)[1]))
                    row = db.execute(
                        """SELECT e.*, e.item_sku AS sku, e.item_name AS item_name,
                                  e.item_location AS location,
                                  COALESCE((SELECT SUM(CASE
                                      WHEN replay.event_type='CONSUMPTION' THEN -replay.quantity
                                      ELSE replay.quantity END)
                                      FROM stock_events replay
                                      WHERE replay.item_id=e.item_id AND replay.id<=e.id), 0) AS stock_after
                           FROM stock_events e
                           WHERE e.event_id=?""",
                        (event_id,),
                    ).fetchone()
                    if row is None:
                        raise DomainError("No existe ese evento", 404)
                    event = dict(row)
                    delta = event["quantity"] if event["event_type"] != "CONSUMPTION" else -event["quantity"]
                    event["stock_before"] = event["stock_after"] - delta
                    newer_event = db.execute(
                        "SELECT event_id FROM stock_events WHERE item_id=? AND id>? ORDER BY id ASC LIMIT 1",
                        (event["item_id"], event["id"]),
                    ).fetchone()
                    older_event = db.execute(
                        "SELECT event_id FROM stock_events WHERE item_id=? AND id<? ORDER BY id DESC LIMIT 1",
                        (event["item_id"], event["id"]),
                    ).fetchone()
                    event["newer_event_id"] = newer_event["event_id"] if newer_event else None
                    event["older_event_id"] = older_event["event_id"] if older_event else None
                    self.send_json(200, {"event": event})
                elif path == "/api/events":
                    params = parse_qs(urlparse(self.path).query)
                    item_id = parse_positive_id(params["item_id"][0]) if params.get("item_id") else None
                    event_type = params.get("type", [None])[0]
                    direction = params.get("direction", [None])[0]
                    search_term = params.get("q", [""])[0].strip()
                    from_date = parse_date_filter(params, "from")
                    to_date = parse_date_filter(params, "to")
                    if from_date and to_date and from_date > to_date:
                        raise DomainError("from no puede ser posterior a to")
                    if len(search_term) > 120:
                        raise DomainError("La búsqueda debe tener 120 caracteres como máximo")
                    if event_type is not None and event_type not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
                        raise DomainError("Tipo de movimiento no válido")
                    if direction not in {None, "in", "out"}:
                        raise DomainError("direction debe ser in o out")
                    limit = int(params.get("limit", ["50"])[0])
                    before_id = parse_positive_id(params["before_id"][0]) if params.get("before_id") else None
                    if limit < 1 or limit > 100:
                        raise DomainError("limit debe estar entre 1 y 100")
                    balance_source = EVENTS_WITH_BALANCES_SQL
                    balance_args: list[int] = []
                    if item_id is not None:
                        # The window is partitioned by item_id, so filtering its source to one item preserves its balances.
                        balance_source += " WHERE source.item_id = ?"
                        balance_args.append(item_id)
                    query = f"""SELECT e.*, e.item_sku AS sku, e.item_name AS item_name,
                               e.item_location AS location
                               FROM ({balance_source}) e"""
                    filter_clauses = []
                    filter_args: list[int | str] = []
                    if item_id is not None:
                        filter_clauses.append("e.item_id = ?")
                        filter_args.append(item_id)
                    if event_type is not None:
                        filter_clauses.append("e.event_type = ?")
                        filter_args.append(event_type)
                    if direction is not None:
                        operator = "> 0" if direction == "in" else "< 0"
                        filter_clauses.append(f"CASE WHEN e.event_type='CONSUMPTION' THEN -e.quantity ELSE e.quantity END {operator}")
                    if search_term:
                        filter_clauses.append("(e.event_id LIKE ? ESCAPE '\\' OR normalize_search_text(e.event_type) LIKE ? ESCAPE '\\' OR normalize_search_text(e.item_sku) LIKE ? ESCAPE '\\' OR normalize_search_text(e.item_name) LIKE ? ESCAPE '\\' OR normalize_search_text(e.item_location) LIKE ? ESCAPE '\\' OR normalize_search_text(e.reason) LIKE ? ESCAPE '\\')")
                        pattern = like_contains(normalize_search_text(search_term))
                        filter_args.extend((pattern, pattern, pattern, pattern, pattern, pattern))
                    if from_date:
                        filter_clauses.append("substr(e.occurred_at, 1, 10) >= ?")
                        filter_args.append(from_date)
                    if to_date:
                        filter_clauses.append("substr(e.occurred_at, 1, 10) <= ?")
                        filter_args.append(to_date)
                    matching_query = "SELECT COUNT(*) FROM stock_events e"
                    if filter_clauses:
                        matching_query += " WHERE " + " AND ".join(filter_clauses)
                    matching_count = db.execute(matching_query, filter_args).fetchone()[0]
                    clauses = list(filter_clauses)
                    args = balance_args + list(filter_args)
                    if before_id is not None:
                        clauses.append("e.id < ?")
                        args.append(before_id)
                    if clauses:
                        query += " WHERE " + " AND ".join(clauses)
                    query += " ORDER BY e.id DESC LIMIT ?"
                    args.append(limit + 1)
                    selected_rows = db.execute(query, args).fetchall()
                    has_more = len(selected_rows) > limit
                    events = [dict(row) for row in selected_rows[:limit]]
                    for event in events:
                        if event["event_type"] == "RECEIPT":
                            delta = event["quantity"]
                        elif event["event_type"] == "CONSUMPTION":
                            delta = -event["quantity"]
                        else:
                            delta = event["quantity"]
                        event["stock_before"] = event["stock_after"] - delta
                    total_count = db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0]
                    self.send_json(200, {
                        "events": events,
                        "total_count": total_count,
                        "matching_count": matching_count,
                        "has_more": has_more,
                        "next_before_id": events[-1]["id"] if events else None,
                    })
                else:
                    self.send_json(404, {"error": "Ruta API no encontrada"})
        except (DomainError, ValueError) as error:
            self.send_json(error.status if isinstance(error, DomainError) else 400,
                           {"error": str(error)})
        except sqlite3.OperationalError as error:
            if not is_database_busy(error):
                raise
            send_database_busy(self)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        item_import_paths = {"/api/items/import.csv", "/api/items/import.csv/preview"}
        count_sheet_paths = {"/api/items/count-sheet/import", "/api/items/count-sheet/preview"}
        minimum_stock_paths = {"/api/items/minimum-stock/import", "/api/items/minimum-stock/preview"}
        location_sheet_paths = {"/api/items/location-sheet/import", "/api/items/location-sheet/preview"}
        crud_stock_paths = {"/api/items/crud-stock/import", "/api/items/crud-stock/preview"}
        if path in item_import_paths | count_sheet_paths | minimum_stock_paths | location_sheet_paths | crud_stock_paths:
            try:
                is_count_sheet = path in count_sheet_paths
                is_minimum_sheet = path in minimum_stock_paths
                is_location_sheet = path in location_sheet_paths
                is_crud_stock_sheet = path in crud_stock_paths
                content = self.body_csv(10_000_000 if is_count_sheet or is_minimum_sheet or is_location_sheet or is_crud_stock_sheet else 1_000_000)
                with connect() as db:
                    if path.endswith("/preview"):
                        preview = (
                            preview_count_sheet(db, content) if is_count_sheet else
                            preview_minimum_stock_sheet(db, content) if is_minimum_sheet else
                            preview_location_sheet(db, content) if is_location_sheet else
                            preview_crud_stock_sheet(db, content) if is_crud_stock_sheet else
                            preview_items_csv(db, content)
                        )
                        self.send_json(200, preview)
                    else:
                        result = (
                            import_count_sheet(db, content) if is_count_sheet else
                            import_minimum_stock_sheet(db, content) if is_minimum_sheet else
                            import_location_sheet(db, content) if is_location_sheet else
                            import_crud_stock_sheet(db, content) if is_crud_stock_sheet else
                            import_items_csv(db, content)
                        )
                        self.send_json(201 if not is_count_sheet and not is_minimum_sheet and not is_location_sheet and not is_crud_stock_sheet else 200, result)
            except DomainError as error:
                self.send_json(error.status, {"error": str(error)})
            except sqlite3.IntegrityError:
                message = (
                    "La hoja de recuento entra en conflicto con movimientos existentes" if is_count_sheet else
                    "La hoja de mínimos entra en conflicto con los artículos existentes" if is_minimum_sheet else
                    "La hoja de ubicaciones entra en conflicto con los artículos existentes" if is_location_sheet else
                    "La hoja de stock CRUD entra en conflicto con los artículos existentes" if is_crud_stock_sheet else
                    "El CSV entra en conflicto con los artículos existentes"
                )
                self.send_json(409, {"error": message})
            except sqlite3.OperationalError as error:
                if not is_database_busy(error):
                    raise
                send_database_busy(self)
            return
        try:
            data = self.body_json()
            with connect() as db:
                if path == "/api/items":
                    self.send_json(201, {"item": create_item(db, data)})
                elif path == "/api/demo/seed":
                    self.send_json(201, seed_demo(db))
                elif path == "/api/projection/rebuild":
                    item_id = data.get("item_id")
                    if item_id is not None:
                        item_id = parse_positive_id(item_id)
                    self.send_json(200, rebuild_projection(db, item_id))
                else:
                    match = re.fullmatch(r"/api/items/(\d+)/(movements|corrections)", path)
                    if not match:
                        self.send_json(404, {"error": "Ruta API no encontrada"})
                        return
                    item_id = int(match.group(1))
                    event_id = normalize_event_id(data.get("event_id"))
                    if match.group(2) == "corrections":
                        target = data.get("target_stock")
                        if isinstance(target, bool) or not isinstance(target, int) or not 0 <= target <= MAX_SAFE_INTEGER:
                            raise DomainError(f"El stock objetivo debe ser un entero entre 0 y {MAX_SAFE_INTEGER}")
                        projection = db.execute(
                            "SELECT quantity, version FROM stock_projection WHERE item_id = ?", (item_id,)
                        ).fetchone()
                        if projection is None:
                            item_or_404(db, item_id)
                            current = 0
                            correction_version = 0
                        else:
                            current = projection["quantity"]
                            correction_version = projection["version"]
                        reason = data.get("reason", "")
                        if not isinstance(reason, str):
                            raise DomainError("El motivo debe ser texto")
                        reason = reason.strip()
                        if event_id is not None:
                            previous = db.execute(
                                "SELECT * FROM stock_events WHERE event_id = ?", (event_id,)
                            ).fetchone()
                            if previous:
                                matches = (
                                    previous["item_id"] == item_id
                                    and previous["event_type"] == "ADJUSTMENT"
                                    and previous["target_stock"] == target
                                    and previous["reason"] == reason
                                )
                                if not matches:
                                    raise DomainError("La clave de idempotencia ya se usó con otros datos", 409)
                                self.send_json(200, {"event": dict(previous), "item": get_item(db, item_id)})
                                return
                        delta = target - current
                        if delta == 0:
                            raise DomainError("El stock ya coincide con el valor indicado")
                        event_type, quantity = "ADJUSTMENT", delta
                    else:
                        event_type = data.get("type")
                        quantity = data.get("quantity")
                    expected = data.get("expected_version")
                    if match.group(2) == "corrections" and expected is None:
                        expected = correction_version
                    if expected is not None and (isinstance(expected, bool) or not isinstance(expected, int) or expected < 0):
                        raise DomainError("expected_version debe ser un entero igual o mayor que cero")
                    result, created = record_event(
                        db, item_id, event_type, quantity, data.get("reason", ""),
                        event_id, expected,
                        target if match.group(2) == "corrections" else None,
                    )
                    self.send_json(201 if created else 200, {"event": result, "item": get_item(db, item_id)})
        except DomainError as error:
            self.send_json(error.status, {"error": str(error)})
        except (TypeError, ValueError) as error:
            self.send_json(400, {"error": str(error) or "Solicitud no válida"})
        except sqlite3.IntegrityError:
            self.send_json(409, {"error": "La operación entra en conflicto con los datos existentes"})
        except sqlite3.OperationalError as error:
            if not is_database_busy(error):
                raise
            send_database_busy(self)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        stock_match = re.fullmatch(r"/api/crud/items/(\d+)/stock", path)
        minimum_match = re.fullmatch(r"/api/items/(\d+)/minimum-stock", path)
        location_match = re.fullmatch(r"/api/items/(\d+)/location", path)
        archive_match = re.fullmatch(r"/api/items/(\d+)/archive", path)
        details_match = re.fullmatch(r"/api/items/(\d+)/details", path)
        if not stock_match and not minimum_match and not location_match and not archive_match and not details_match:
            self.send_json(404, {"error": "Ruta API no encontrada"})
            return
        try:
            match = minimum_match or stock_match or location_match or archive_match or details_match
            item_id = int(match.group(1))
            data = self.body_json()
            if details_match:
                with connect() as db:
                    self.send_json(200, {"item": update_item_details(db, item_id, data)})
                return
            if archive_match:
                archived = data.get("archived")
                if not isinstance(archived, bool):
                    raise DomainError("archived debe ser true o false")
                value = now() if archived else None
                column = "archived_at"
                expected_key = "expected_archived"
            elif location_match:
                location = data.get("location")
                if not isinstance(location, str) or len(location.strip()) > 80:
                    raise DomainError("La ubicación debe tener 80 caracteres como máximo")
                value = location.strip()
                column = "location"
                expected_key = "expected_location"
            elif minimum_match:
                stock = data.get("minimum_stock")
                column = "minimum_stock"
                message = "El stock mínimo debe ser un entero igual o mayor que cero"
                value = stock
                expected_key = "expected_minimum_stock"
            else:
                stock = data.get("stock")
                column = "crud_stock"
                message = "El stock debe ser un entero igual o mayor que cero"
                value = stock
                expected_key = "expected_stock"
            if not location_match and not archive_match and (
                isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_SAFE_INTEGER
            ):
                raise DomainError(f"{message}; el máximo es {MAX_SAFE_INTEGER}")
            with connect() as db:
                db.execute("BEGIN IMMEDIATE")
                item = item_or_404(db, item_id)
                if item["archived_at"] is not None and not archive_match:
                    raise DomainError("El artículo está archivado; restáuralo antes de modificarlo", 409)
                if expected_key and expected_key in data:
                    expected_value = data[expected_key]
                    current_value = item[column]
                    valid_expected = (
                        isinstance(expected_value, bool) if archive_match else
                        isinstance(expected_value, str) if location_match else
                        isinstance(expected_value, int) and not isinstance(expected_value, bool)
                    )
                    if not valid_expected:
                        raise DomainError(f"{expected_key} no es válido")
                    if archive_match:
                        current_value = current_value is not None
                    if expected_value != current_value:
                        message = (
                            "El estado de archivo cambió en otra sesión. Actualiza el catálogo antes de volver a intentarlo."
                            if archive_match else
                            "El dato cambió en otra sesión. Se actualizó el catálogo; revisa el valor antes de volver a guardar."
                        )
                        raise DomainError(message, 409)
                db.execute(f"UPDATE items SET {column}=? WHERE id=?", (value, item_id))
                db.commit()
                self.send_json(200, {"item": get_item(db, item_id)})
        except DomainError as error:
            self.send_json(error.status, {"error": str(error)})
        except sqlite3.IntegrityError:
            self.send_json(409, {"error": "Ya existe un artículo con ese código"})
        except sqlite3.OperationalError as error:
            if not is_database_busy(error):
                raise
            send_database_busy(self)


def parse_positive_id(value: object) -> int:
    if isinstance(value, bool):
        raise DomainError("El identificador no es válido")
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise DomainError("El identificador no es válido")
    if result < 1:
        raise DomainError("El identificador no es válido")
    return result


if __name__ == "__main__":
    try:
        initialize()
    except (OSError, sqlite3.Error) as error:
        raise SystemExit(f"No se pudo preparar la base SQLite {DB_PATH}: {error}") from error
    if not is_loopback_host(HOST):
        print("Aviso: INVENTORY_HOST no es una dirección de loopback reconocida y la aplicación no incluye autenticación.")
    display_host = f"[{HOST}]" if is_ipv6_host(HOST) else HOST
    try:
        with create_http_server(HOST, PORT, Handler) as server:
            print(f"Almacén disponible en http://{display_host}:{PORT} (SQLite: {DB_PATH})")
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido")
    except OSError as error:
        raise SystemExit(f"No se pudo iniciar el servidor en {HOST}:{PORT}: {error}") from error
