"""Valida y restaura una copia SQLite sin conexión para el almacén local."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

# La restauración no inicia un servidor; sus opciones de red no deben impedirla.
os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"
import app


REQUIRED_COLUMNS = {
    "items": {"id", "sku", "name", "crud_stock", "created_at"},
    "stock_projection": {"item_id", "quantity", "version", "updated_at"},
    "stock_events": {
        "id", "event_id", "item_id", "version", "event_type", "quantity", "reason", "occurred_at",
    },
}
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


class RestoreError(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_audit_report(report_argument: str, source_path: Path, target_path: Path, checksum: str, summary: dict) -> Path:
    requested_path = Path(report_argument).expanduser()
    if requested_path.is_symlink():
        raise RestoreError("No se sobrescribe un enlace simbólico al guardar el informe.")
    report_path = requested_path.resolve()
    if report_path in {source_path, target_path}:
        raise RestoreError("El informe debe guardarse en una ruta distinta de la copia y la base configurada.")
    if report_path.exists():
        raise RestoreError(f"El informe ya existe y no se sobrescribirá: {report_path}")
    if not report_path.parent.is_dir():
        raise RestoreError(f"El directorio del informe no existe: {report_path.parent}")

    report = {
        "format": "almacen-audit-report",
        "version": 1,
        "backup_filename": source_path.name,
        "sha256": checksum,
        "sqlite_integrity": "ok",
        "items": summary["items"],
        "events": summary["events"],
        "consistent": summary["consistent"],
        "projection_rebuilt_in_temporary_copy": summary["projection_rebuilt"],
        "mismatch_count": summary["mismatches"],
        "mismatches": summary["audit_mismatches"],
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=".almacen-audit-",
            suffix=".tmp",
            dir=report_path.parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        if report_path.exists():
            raise RestoreError(f"El informe ya existe y no se sobrescribirá: {report_path}")
        os.replace(temporary_path, report_path)
        temporary_path = None
        return report_path
    except OSError as error:
        raise RestoreError(f"No se pudo guardar el informe de auditoría: {error}") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def validate_source_schema(db: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    missing_tables = set(REQUIRED_COLUMNS) - tables
    if missing_tables:
        raise RestoreError(f"La copia no contiene las tablas de inventario requeridas: {', '.join(sorted(missing_tables))}.")
    for table, required_columns in REQUIRED_COLUMNS.items():
        columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        missing_columns = required_columns - columns
        if missing_columns:
            raise RestoreError(
                f"La tabla {table} no contiene las columnas requeridas: {', '.join(sorted(missing_columns))}."
            )


def stage_backup(source_path: Path, staged_path: Path) -> dict:
    source = None
    staged = None
    try:
        source = sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True, timeout=10)
        integrity_rows = source.execute("PRAGMA integrity_check").fetchall()
        if integrity_rows != [("ok",)]:
            raise RestoreError("La copia SQLite no supera PRAGMA integrity_check.")
        validate_source_schema(source)
        staged = sqlite3.connect(staged_path, timeout=10)
        source.backup(staged)
    except sqlite3.Error as error:
        raise RestoreError(f"No se pudo leer o validar la copia SQLite: {error}") from error
    finally:
        if staged is not None:
            staged.close()
        if source is not None:
            source.close()

    previous_path = app.DB_PATH
    db = None
    try:
        app.DB_PATH = staged_path
        app.initialize()
        db = app.connect()
        integrity_rows = db.execute("PRAGMA integrity_check").fetchall()
        if [row[0] for row in integrity_rows] != ["ok"]:
            raise RestoreError("La copia migrada no supera PRAGMA integrity_check.")
        foreign_key_errors = db.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise RestoreError(f"La copia contiene {len(foreign_key_errors)} referencias SQLite inválidas.")
        audit = app.audit_projection(db)
        projection_rebuilt = False
        if not audit["consistent"] and audit["repairable"]:
            app.rebuild_projection(db)
            audit = app.audit_projection(db)
            projection_rebuilt = audit["consistent"]
        return {
            "items": db.execute("SELECT COUNT(*) FROM items").fetchone()[0],
            "events": db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0],
            "consistent": audit["consistent"],
            "repairable": audit["repairable"],
            "projection_rebuilt": projection_rebuilt,
            "mismatches": audit["mismatch_count"],
            "audit_mismatches": audit["mismatches"],
        }
    except app.DomainError as error:
        raise RestoreError(f"El historial no permite reconstruir la proyección: {error}") from error
    except (OSError, sqlite3.Error) as error:
        raise RestoreError(f"La copia no se pudo preparar para esta versión de la aplicación: {error}") from error
    finally:
        if db is not None:
            db.close()
        app.DB_PATH = previous_path


def preserve_current_database(target_path: Path, stamp: str) -> Path | None:
    if not target_path.exists():
        return None
    suffix = target_path.suffix or ".sqlite"
    base_name = f"{target_path.stem}-antes-restauracion-{stamp}"
    safety_path = None
    for sequence in range(10000):
        sequence_suffix = "" if sequence == 0 else f"-{sequence}"
        candidate_name = f"{base_name}{sequence_suffix}{suffix}"
        candidate = target_path.with_name(candidate_name)
        if candidate.exists() or any(Path(f"{candidate}{sidecar}").exists() for sidecar in SIDECAR_SUFFIXES):
            continue
        try:
            # Reserva el nombre de forma exclusiva para no pisar un resguardo anterior.
            with candidate.open("xb"):
                pass
        except FileExistsError:
            continue
        safety_path = candidate
        break
    if safety_path is None:
        raise RestoreError("No se encontró un nombre libre para preservar la base actual.")
    source = None
    destination = None
    try:
        source = sqlite3.connect(target_path, timeout=10)
        destination = sqlite3.connect(safety_path, timeout=10)
        source.backup(destination)
        integrity_rows = destination.execute("PRAGMA integrity_check").fetchall()
        if integrity_rows != [("ok",)]:
            raise sqlite3.DatabaseError("La copia previa no supera integrity_check")
    except sqlite3.Error:
        if destination is not None:
            destination.close()
            destination = None
        if source is not None:
            source.close()
            source = None
        try:
            shutil.copy2(target_path, safety_path)
        except OSError as error:
            safety_path.unlink(missing_ok=True)
            raise RestoreError(f"No se pudo preservar la base actual antes de restaurar: {error}") from error
    finally:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
    return safety_path


def archive_sidecars(target_path: Path, archive_base: Path, stamp: str) -> list[tuple[Path, Path]]:
    moved: list[tuple[Path, Path]] = []
    for suffix in SIDECAR_SUFFIXES:
        sidecar = Path(f"{target_path}{suffix}")
        if not sidecar.exists():
            continue
        archived = Path(f"{archive_base}{suffix}")
        if archived.exists():
            archived = Path(f"{archive_base}-{stamp}{suffix}")
        try:
            os.replace(sidecar, archived)
            moved.append((sidecar, archived))
        except OSError as error:
            restore_sidecars(moved)
            raise RestoreError(
                f"No se pudieron apartar los archivos SQLite auxiliares. Asegúrate de que el servidor esté detenido: {error}"
            ) from error
    return moved


def restore_sidecars(moved: list[tuple[Path, Path]]) -> None:
    for original, archived in reversed(moved):
        if archived.exists():
            os.replace(archived, original)


def usage() -> str:
    return (
        "Uso:\n"
        "  python restore_backup.py <copia.sqlite>          Validar y restaurar con confirmación\n"
        "  python restore_backup.py --check <copia.sqlite> [--report <informe.json>]\n"
        "      Validar y exportar el informe sin cambiar la base actual\n"
        "  python restore_backup.py --allow-inconsistent <copia.sqlite>\n"
        "      Permitir restaurar un historial incoherente con confirmación adicional"
    )


def main(arguments: list[str]) -> int:
    verify_only = arguments[:1] == ["--check"]
    allow_inconsistent = not verify_only and arguments[:1] == ["--allow-inconsistent"]
    report_argument = None
    if verify_only:
        if len(arguments) == 2:
            source_argument = arguments[1]
        elif len(arguments) == 4 and arguments[2] == "--report":
            source_argument, report_argument = arguments[1], arguments[3]
        else:
            source_argument = None
    elif allow_inconsistent:
        source_argument = arguments[1] if len(arguments) == 2 else None
    else:
        source_argument = arguments[0] if len(arguments) == 1 else None
    if source_argument is None:
        print(usage(), file=sys.stderr)
        return 2

    try:
        source_path = Path(source_argument).expanduser().resolve(strict=True)
        target_path = app.DB_PATH.resolve()
        if not source_path.is_file():
            raise RestoreError("La ruta de la copia no es un archivo.")
        if source_path == target_path:
            raise RestoreError("La copia de origen no puede ser el archivo de base de datos configurado.")
        if not verify_only:
            target_path.parent.mkdir(parents=True, exist_ok=True)

        staging_parent = None if verify_only else target_path.parent
        with tempfile.TemporaryDirectory(prefix="almacen-restore-", dir=staging_parent) as temporary_directory:
            staged_path = Path(temporary_directory) / "restaurada.sqlite"
            summary = stage_backup(source_path, staged_path)
            checksum = sha256_file(source_path)
            named_prefix = re.search(r"-([0-9a-f]{12})\.sqlite$", source_path.name, re.IGNORECASE)
            if named_prefix and checksum[:12].casefold() != named_prefix.group(1).casefold():
                raise RestoreError("El SHA-256 no coincide con el prefijo del nombre de la copia.")

            print(f"Copia SQLite íntegra · SHA-256 {checksum}")
            print(f"Artículos: {summary['items']} · movimientos: {summary['events']}")
            if summary["projection_rebuilt"]:
                print("La proyección se reconstruyó en la copia temporal; el registro de movimientos no se modificó.")
            if not summary["consistent"] and not summary["repairable"]:
                print(
                    f"Alerta: la auditoría encuentra {summary['mismatches']} incidencias en el historial; "
                    "no se pueden corregir reconstruyendo la proyección."
                )
            if verify_only:
                if report_argument:
                    report_path = write_audit_report(report_argument, source_path, target_path, checksum, summary)
                    print(f"Informe de auditoría guardado en {report_path}.")
                print("Verificación terminada; la base actual no se ha modificado.")
                return 0 if summary["consistent"] else 1
            if not summary["consistent"] and not summary["repairable"] and not allow_inconsistent:
                raise RestoreError(
                    "La copia contiene movimientos incoherentes y no se restaurará por defecto. "
                    "Revisa el informe o usa --allow-inconsistent para una recuperación explícita."
                )

            try:
                confirmation = input(
                    f"Asegúrate de que el servidor está detenido. Escribe RESTAURAR para reemplazar {target_path}: "
                )
            except EOFError:
                print("Restauración cancelada; no se recibió confirmación y la base actual no se ha modificado.")
                return 1
            if confirmation != "RESTAURAR":
                print("Restauración cancelada; la base actual no se ha modificado.")
                return 1

            if not summary["consistent"] and not summary["repairable"]:
                try:
                    acknowledgement = input(
                        "La copia conserva movimientos incoherentes. Escribe RESTAURAR HISTORIAL INCOHERENTE para continuar: "
                    )
                except EOFError:
                    print("Restauración cancelada; no se recibió la confirmación adicional.")
                    return 1
                if acknowledgement != "RESTAURAR HISTORIAL INCOHERENTE":
                    print("Restauración cancelada; no se recibió la confirmación adicional.")
                    return 1

            stamp = app.utc_file_timestamp()
            safety_path = preserve_current_database(target_path, stamp)
            archive_base = safety_path or target_path.with_name(f"{target_path.name}-auxiliar-{stamp}")
            moved_sidecars = archive_sidecars(target_path, archive_base, stamp)
            try:
                os.replace(staged_path, target_path)
            except OSError as error:
                restore_sidecars(moved_sidecars)
                raise RestoreError(
                    f"No se pudo reemplazar la base. Confirma que el servidor esté detenido: {error}"
                ) from error

            print(f"Base restaurada en {target_path}.")
            if safety_path:
                print(f"La base anterior se preservó en {safety_path}.")
            if moved_sidecars:
                print("Los archivos SQLite auxiliares anteriores se preservaron junto a la copia previa.")
            if not summary["consistent"]:
                print("Aviso: inicia la aplicación en modo local y revisa la auditoría antes de operar con el inventario.")
            print("Inicia de nuevo el servidor para aplicar la base restaurada.")
            return 0
    except (OSError, sqlite3.Error, RestoreError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
