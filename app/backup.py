from __future__ import annotations

import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .store import LabError
from .utils import sha256_bytes

MAX_ARCHIVE_FILES = 10_000
MAX_UNCOMPRESSED = 500 * 1024 * 1024
MAX_MANIFEST_BYTES = 10 * 1024 * 1024


def restore_backup(backup_path: str | Path, destination: str | Path) -> dict:
    """Stream-validate a backup into staging, then atomically publish it."""
    backup = Path(backup_path).expanduser().resolve()
    dest_input = Path(destination).expanduser()
    if dest_input.is_symlink():
        raise LabError("El destino no puede ser un enlace simbólico.")
    dest = dest_input.resolve(strict=False)
    if not backup.is_file():
        raise LabError("No se encuentra el respaldo.")
    destination_existed = dest.exists()
    if destination_existed and (not dest.is_dir() or any(dest.iterdir())):
        raise LabError("El destino de restauración debe ser un directorio vacío o no existir.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = None

    try:
        with zipfile.ZipFile(backup, "r") as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise LabError("El respaldo tiene demasiados archivos.")
            if any(info.is_dir() for info in infos):
                raise LabError("El respaldo no debe incluir entradas de directorio; contiene una estructura no canónica.")
            total = sum(info.file_size for info in infos)
            if total > MAX_UNCOMPRESSED:
                raise LabError("El respaldo supera el tamaño descomprimido permitido.")

            names: set[str] = set()
            for info in infos:
                name = info.filename
                path = PurePosixPath(name)
                if (
                    not name or "\x00" in name or "\\" in name or path.is_absolute()
                    or path.as_posix() != name
                    or any(part in ("", ".", "..") for part in path.parts)
                    or (path.parts and ":" in path.parts[0])
                ):
                    raise LabError(f"Ruta no permitida en ZIP: {name!r}")
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise LabError(f"El ZIP contiene un enlace simbólico: {name}")
                file_type = stat.S_IFMT(mode)
                if file_type not in (0, stat.S_IFREG):
                    raise LabError(f"El ZIP contiene un tipo de archivo especial: {name}")
                if info.flag_bits & 0x1:
                    raise LabError(f"El ZIP contiene un archivo cifrado no compatible: {name}")
                if name in names:
                    raise LabError(f"Nombre duplicado dentro del ZIP: {name}")
                names.add(name)

            file_names = names - {"SHA256SUMS"}
            if "SHA256SUMS" not in names:
                raise LabError("El respaldo no contiene SHA256SUMS.")
            if archive.getinfo("SHA256SUMS").file_size > MAX_MANIFEST_BYTES:
                raise LabError("SHA256SUMS supera el tamaño permitido.")
            try:
                lines = archive.read("SHA256SUMS").decode("utf-8").splitlines()
            except UnicodeDecodeError as exc:
                raise LabError("SHA256SUMS no está codificado en UTF-8.") from exc
            expected: dict[str, str] = {}
            for line in lines:
                if not line.strip():
                    continue
                digest, separator, name = line.partition("  ")
                if not separator or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise LabError("SHA256SUMS tiene un formato inválido.")
                if name in expected:
                    raise LabError(f"SHA256SUMS contiene una ruta duplicada: {name}")
                expected[name] = digest
            if file_names != set(expected):
                raise LabError("SHA256SUMS no enumera exactamente el contenido del respaldo.")
            if "labforense.sqlite3" not in file_names:
                raise LabError("El respaldo no contiene labforense.sqlite3.")

            staging = Path(tempfile.mkdtemp(prefix="lf04-restore-", dir=str(dest.parent)))
            # Stream each item to staging and hash it in blocks; no full archive in RAM.
            for name in sorted(file_names):
                info = archive.getinfo(name)
                target = staging.joinpath(*PurePosixPath(name).parts)
                resolved = target.resolve(strict=False)
                if staging.resolve() not in resolved.parents:
                    raise LabError("Ruta de extracción fuera del destino temporal.")
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = __import__("hashlib").sha256()
                written = 0
                with archive.open(info, "r") as source, target.open("xb") as output:
                    while True:
                        block = source.read(1024 * 1024)
                        if not block:
                            break
                        written += len(block)
                        if written > info.file_size or written > MAX_UNCOMPRESSED:
                            raise LabError(f"Tamaño inesperado durante extracción: {name}")
                        digest.update(block)
                        output.write(block)
                if written != info.file_size:
                    raise LabError(f"Tamaño incompleto durante extracción: {name}")
                if digest.hexdigest() != expected[name]:
                    raise LabError(f"Hash incorrecto en el respaldo: {name}")
                try:
                    target.chmod(0o600)
                except OSError:
                    pass

        db_path = staging / "labforense.sqlite3"
        uri = db_path.as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        try:
            check = connection.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise LabError("La base SQLite del respaldo no supera quick_check.")
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "projects" not in tables or "artifacts" not in tables:
                raise LabError("La base del respaldo no tiene el esquema esperado de LabForense.")
        finally:
            connection.close()

        # One directory rename publishes the fully verified restoration.
        if dest.exists():
            dest.rmdir()
        try:
            os.replace(staging, dest)
            staging = None
        except Exception:
            if destination_existed and not dest.exists():
                dest.mkdir(parents=True, exist_ok=True)
            raise

        return {
            "status": "RESTORED_TO_NEW_DIRECTORY",
            "files": len(file_names),
            "destination": str(dest),
            "database_check": "ok",
        }
    except zipfile.BadZipFile as exc:
        raise LabError("El archivo no es un ZIP válido o tiene CRC incorrecto.") from exc
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
