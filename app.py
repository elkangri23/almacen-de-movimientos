"""Small inventory demo: mutable CRUD stock beside an event-sourced ledger."""

from __future__ import annotations

import json
import csv
import io
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("INVENTORY_DB", ROOT / "data" / "inventory.db"))
HOST = os.environ.get("INVENTORY_HOST", "127.0.0.1")
PORT = int(os.environ.get("INVENTORY_PORT", "8000"))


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


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


def initialize() -> None:
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                crud_stock INTEGER NOT NULL DEFAULT 0 CHECK (crud_stock >= 0),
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
                event_type TEXT NOT NULL CHECK (event_type IN ('RECEIPT', 'CONSUMPTION', 'ADJUSTMENT')),
                quantity INTEGER NOT NULL CHECK (quantity <> 0),
                target_stock INTEGER,
                reason TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                UNIQUE(item_id, version)
            );
            CREATE INDEX IF NOT EXISTS idx_events_item_id ON stock_events(item_id, id DESC);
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


def item_or_404(db: sqlite3.Connection, item_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise DomainError("No existe ese artículo", 404)
    return row


def create_item(db: sqlite3.Connection, data: dict) -> dict:
    sku = str(data.get("sku", "")).strip()
    name = str(data.get("name", "")).strip()
    if not sku or len(sku) > 40:
        raise DomainError("El código es obligatorio y debe tener 40 caracteres como máximo")
    if not name or len(name) > 120:
        raise DomainError("El nombre es obligatorio y debe tener 120 caracteres como máximo")
    stamp = now()
    try:
        with db:
            cur = db.execute(
                "INSERT INTO items(sku, name, created_at) VALUES (?, ?, ?)",
                (sku, name, stamp),
            )
            item_id = cur.lastrowid
            db.execute(
                "INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, 0, 0, ?)",
                (item_id, stamp),
            )
    except sqlite3.IntegrityError:
        raise DomainError("Ya existe un artículo con ese código", 409)
    return get_item(db, item_id)


def get_item(db: sqlite3.Connection, item_id: int) -> dict:
    row = db.execute(
        """SELECT i.id, i.sku, i.name, i.crud_stock, i.created_at,
                  COALESCE(p.quantity, 0) AS event_stock,
                  COALESCE(p.version, 0) AS version,
                  p.updated_at AS projection_updated_at
           FROM items i LEFT JOIN stock_projection p ON p.item_id = i.id
           WHERE i.id = ?""",
        (item_id,),
    ).fetchone()
    if row is None:
        raise DomainError("No existe ese artículo", 404)
    return dict(row)


def list_items(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """SELECT i.id, i.sku, i.name, i.crud_stock, i.created_at,
                  COALESCE(p.quantity, 0) AS event_stock,
                  COALESCE(p.version, 0) AS version,
                  p.updated_at AS projection_updated_at
           FROM items i LEFT JOIN stock_projection p ON p.item_id = i.id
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
) -> dict:
    if event_type not in {"RECEIPT", "CONSUMPTION", "ADJUSTMENT"}:
        raise DomainError("Tipo de movimiento no válido")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity == 0:
        raise DomainError("La cantidad debe ser un entero distinto de cero")
    if event_type in {"RECEIPT", "CONSUMPTION"} and quantity < 1:
        raise DomainError("La cantidad debe ser positiva")
    reason = reason.strip()
    if not reason or len(reason) > 240:
        raise DomainError("Indica un motivo de hasta 240 caracteres")
    if event_id is not None and not isinstance(event_id, str):
        raise DomainError("La clave de idempotencia debe ser un UUID válido")
    event_id = (event_id or str(uuid.uuid4())).strip()
    try:
        uuid.UUID(event_id)
    except ValueError:
        raise DomainError("La clave de idempotencia debe ser un UUID válido")

    db.execute("BEGIN IMMEDIATE")
    try:
        item_or_404(db, item_id)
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
            return dict(existing)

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

        stamp = now()
        next_version = version + 1
        db.execute(
            """INSERT INTO stock_events(event_id, item_id, version, event_type, quantity,
               target_stock, reason, occurred_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (event_id, item_id, next_version, event_type, quantity, target_stock, reason, stamp),
        )
        db.execute(
            """INSERT INTO stock_projection(item_id, quantity, version, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET quantity=excluded.quantity,
                   version=excluded.version, updated_at=excluded.updated_at""",
            (item_id, new_stock, next_version, stamp),
        )
        row = db.execute("SELECT * FROM stock_events WHERE event_id = ?", (event_id,)).fetchone()
        db.commit()
        return dict(row)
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
            events = db.execute(
                "SELECT event_type, quantity FROM stock_events WHERE item_id = ? ORDER BY id",
                (item["id"],),
            ).fetchall()
            for event in events:
                if event["event_type"] == "RECEIPT":
                    current += event["quantity"]
                elif event["event_type"] == "CONSUMPTION":
                    current -= event["quantity"]
                else:
                    current += event["quantity"]
                if current < 0:
                    raise DomainError(f"El historial del artículo {item['id']} produce stock negativo", 409)
                version += 1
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


def audit_projection(db: sqlite3.Connection) -> dict:
    rows = db.execute(
        """SELECT i.id AS item_id, i.sku, i.name,
                  p.quantity AS projected_stock, p.version AS projected_version,
                  COUNT(e.id) AS replayed_version,
                  COALESCE(SUM(CASE
                      WHEN e.event_type='RECEIPT' THEN e.quantity
                      WHEN e.event_type='CONSUMPTION' THEN -e.quantity
                      WHEN e.event_type='ADJUSTMENT' THEN e.quantity
                      ELSE 0 END), 0) AS replayed_stock
           FROM items i
           LEFT JOIN stock_projection p ON p.item_id=i.id
           LEFT JOIN stock_events e ON e.item_id=i.id
           GROUP BY i.id, i.sku, i.name, p.quantity, p.version
           ORDER BY i.id"""
    ).fetchall()
    mismatches = []
    for row in rows:
        missing_projection = row["projected_stock"] is None or row["projected_version"] is None
        if (
            missing_projection
            or row["projected_stock"] != row["replayed_stock"]
            or row["projected_version"] != row["replayed_version"]
        ):
            mismatches.append({
                "item_id": row["item_id"],
                "sku": row["sku"],
                "name": row["name"],
                "projected_stock": row["projected_stock"],
                "replayed_stock": row["replayed_stock"],
                "projected_version": row["projected_version"],
                "replayed_version": row["replayed_version"],
                "missing_projection": missing_projection,
            })
    return {
        "consistent": not mismatches,
        "items_checked": len(rows),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AlmacenMovimientos/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_json(self, status: int, value: object) -> None:
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def body_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 64_000:
                raise DomainError("La solicitud es demasiado grande", 413)
            value = json.loads(self.rfile.read(length) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise DomainError("El cuerpo debe contener JSON válido")
        if not isinstance(value, dict):
            raise DomainError("El cuerpo JSON debe ser un objeto")
        return value

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/" or path in {"/app.js", "/styles.css", "/history.css", "/status.css"}:
            name = "index.html" if path == "/" else path[1:]
            target = ROOT / "static" / name
            if not target.is_file():
                self.send_error(404)
                return
            payload = target.read_bytes()
            content_type = "text/html" if name.endswith(".html") else (
                "text/javascript" if name.endswith(".js") else "text/css"
            )
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        try:
            with connect() as db:
                if path == "/api/events/export.csv":
                    params = parse_qs(urlparse(self.path).query)
                    item_id = parse_positive_id(params["item_id"][0]) if params.get("item_id") else None
                    query = """SELECT e.*, i.sku, i.name AS item_name
                               FROM stock_events e JOIN items i ON i.id=e.item_id"""
                    args: tuple = ()
                    if item_id is not None:
                        query += " WHERE e.item_id = ?"
                        args = (item_id,)
                    query += " ORDER BY e.id"
                    output = io.StringIO(newline="")
                    writer = csv.writer(output)
                    writer.writerow([
                        "event_id", "fecha_utc", "codigo", "articulo", "version",
                        "tipo", "cantidad", "variacion_stock", "stock_objetivo", "motivo",
                    ])
                    for row in db.execute(query, args):
                        delta = row["quantity"] if row["event_type"] != "CONSUMPTION" else -row["quantity"]
                        writer.writerow([
                            row["event_id"], row["occurred_at"], spreadsheet_safe_text(row["sku"]),
                            spreadsheet_safe_text(row["item_name"]),
                            row["version"], row["event_type"], row["quantity"], delta,
                            "" if row["target_stock"] is None else row["target_stock"],
                            spreadsheet_safe_text(row["reason"]),
                        ])
                    payload = output.getvalue().encode("utf-8-sig")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", 'attachment; filename="almacen-movimientos.csv"')
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(payload)
                elif path == "/api/health":
                    self.send_json(200, {"status": "ok"})
                elif path == "/api/projection/status":
                    self.send_json(200, audit_projection(db))
                elif path == "/api/items":
                    self.send_json(200, {"items": list_items(db)})
                elif path == "/api/events":
                    params = parse_qs(urlparse(self.path).query)
                    item_id = parse_positive_id(params["item_id"][0]) if params.get("item_id") else None
                    limit = int(params.get("limit", ["50"])[0])
                    before_id = parse_positive_id(params["before_id"][0]) if params.get("before_id") else None
                    if limit < 1 or limit > 100:
                        raise DomainError("limit debe estar entre 1 y 100")
                    query = """SELECT e.*, i.sku, i.name AS item_name
                               FROM stock_events e JOIN items i ON i.id=e.item_id"""
                    clauses = []
                    args: list[int] = []
                    if item_id is not None:
                        clauses.append("e.item_id = ?")
                        args.append(item_id)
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
                    item_ids = sorted({event["item_id"] for event in events})
                    balances: dict[int, int] = {}
                    if item_ids:
                        placeholders = ",".join("?" for _ in item_ids)
                        current_stocks = {
                            row["item_id"]: row["quantity"]
                            for row in db.execute(
                                f"SELECT item_id, quantity FROM stock_projection WHERE item_id IN ({placeholders})",
                                item_ids,
                            )
                        }
                        latest_page_ids = {}
                        for event in events:
                            latest_page_ids.setdefault(event["item_id"], event["id"])
                        for event_item_id, latest_id in latest_page_ids.items():
                            future_delta = db.execute(
                                """SELECT COALESCE(SUM(CASE
                                       WHEN event_type='RECEIPT' THEN quantity
                                       WHEN event_type='CONSUMPTION' THEN -quantity
                                       ELSE quantity END), 0)
                                   FROM stock_events WHERE item_id=? AND id>?""",
                                (event_item_id, latest_id),
                            ).fetchone()[0]
                            balances[event_item_id] = current_stocks.get(event_item_id, 0) - future_delta
                    for event in events:
                        balance_after = balances.get(event["item_id"], 0)
                        event["stock_after"] = balance_after
                        if event["event_type"] == "RECEIPT":
                            delta = event["quantity"]
                        elif event["event_type"] == "CONSUMPTION":
                            delta = -event["quantity"]
                        else:
                            delta = event["quantity"]
                        balances[event["item_id"]] = balance_after - delta
                    total_count = db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0]
                    self.send_json(200, {
                        "events": events,
                        "total_count": total_count,
                        "has_more": has_more,
                        "next_before_id": events[-1]["id"] if events else None,
                    })
                else:
                    self.send_error(404)
        except (DomainError, ValueError) as error:
            self.send_json(error.status if isinstance(error, DomainError) else 400,
                           {"error": str(error)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            data = self.body_json()
            with connect() as db:
                if path == "/api/items":
                    self.send_json(201, {"item": create_item(db, data)})
                elif path == "/api/projection/rebuild":
                    item_id = data.get("item_id")
                    if item_id is not None:
                        item_id = parse_positive_id(item_id)
                    self.send_json(200, rebuild_projection(db, item_id))
                else:
                    match = re.fullmatch(r"/api/items/(\d+)/(movements|corrections)", path)
                    if not match:
                        self.send_error(404)
                        return
                    item_id = int(match.group(1))
                    if match.group(2) == "corrections":
                        target = data.get("target_stock")
                        if isinstance(target, bool) or not isinstance(target, int) or target < 0:
                            raise DomainError("El stock objetivo debe ser un entero igual o mayor que cero")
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
                        reason = str(data.get("reason", "")).strip()
                        provided_event_id = data.get("event_id")
                        if provided_event_id is not None:
                            if not isinstance(provided_event_id, str):
                                raise DomainError("La clave de idempotencia debe ser un UUID válido")
                            provided_event_id = provided_event_id.strip()
                            try:
                                uuid.UUID(provided_event_id)
                            except ValueError:
                                raise DomainError("La clave de idempotencia debe ser un UUID válido")
                            previous = db.execute(
                                "SELECT * FROM stock_events WHERE event_id = ?", (provided_event_id,)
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
                                self.send_json(201, {"event": dict(previous), "item": get_item(db, item_id)})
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
                    result = record_event(
                        db, item_id, event_type, quantity, str(data.get("reason", "")),
                        data.get("event_id"), expected,
                        target if match.group(2) == "corrections" else None,
                    )
                    self.send_json(201, {"event": result, "item": get_item(db, item_id)})
        except DomainError as error:
            self.send_json(error.status, {"error": str(error)})
        except (TypeError, ValueError) as error:
            self.send_json(400, {"error": str(error) or "Solicitud no válida"})
        except sqlite3.IntegrityError:
            self.send_json(409, {"error": "La operación entra en conflicto con los datos existentes"})

    def do_PATCH(self) -> None:
        match = re.fullmatch(r"/api/crud/items/(\d+)/stock", urlparse(self.path).path)
        if not match:
            self.send_error(404)
            return
        try:
            item_id = int(match.group(1))
            data = self.body_json()
            stock = data.get("stock")
            if isinstance(stock, bool) or not isinstance(stock, int) or stock < 0:
                raise DomainError("El stock debe ser un entero igual o mayor que cero")
            with connect() as db:
                item_or_404(db, item_id)
                db.execute("UPDATE items SET crud_stock=? WHERE id=?", (stock, item_id))
                db.commit()
                self.send_json(200, {"item": get_item(db, item_id)})
        except DomainError as error:
            self.send_json(error.status, {"error": str(error)})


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
    initialize()
    print(f"Almacén disponible en http://{HOST}:{PORT} (SQLite: {DB_PATH})")
    try:
        ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido")
