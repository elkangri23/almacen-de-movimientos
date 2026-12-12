"""Crea una copia SQLite íntegra del almacén en un directorio elegido."""

from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# El comando no inicia un servidor; sus opciones de red no deben impedirlo.
os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"
import app


def create_backup(output_directory: Path) -> tuple[Path, str]:
    output_directory = output_directory.expanduser().resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    if not output_directory.is_dir():
        raise OSError(f"La ruta de destino no es un directorio: {output_directory}")

    payload, filename, expected_checksum = app.create_database_backup()
    checksum = hashlib.sha256(payload).hexdigest()
    if checksum != expected_checksum:
        raise OSError("La copia temporal no coincide con su SHA-256 calculado.")

    destination = output_directory / filename
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".almacen-backup-",
            suffix=".tmp",
            dir=output_directory,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        # El enlace se crea atómicamente cuando el volumen lo admite.
        try:
            os.link(temporary_path, destination)
        except FileExistsError:
            raise
        except OSError:
            # Algunos volúmenes no admiten enlaces duros; reserva el destino sin sobrescribir.
            descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as output:
                    output.write(payload)
                    output.flush()
                    os.fsync(output.fileno())
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
        return destination, checksum
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crear una copia SQLite íntegra del almacén.")
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Directorio local donde guardar la copia verificada.",
    )
    options = parser.parse_args(arguments)
    try:
        backup_path, checksum = create_backup(options.output_dir)
    except (OSError, sqlite3.Error) as error:
        print(f"No se pudo crear la copia: {error}", file=sys.stderr)
        return 1
    print(f"Copia SQLite verificada: {backup_path}")
    print(f"SHA-256: {checksum}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
