"""Lógica de LabForense 0.3, sin interfaz.

Tres reglas gobiernan este archivo:
  1. Se analiza exactamente la copia en memoria cuyo SHA-256 coincide con el registrado.
  2. Nada se omite ni se convierte en silencio: lo que no se entiende se informa o detiene.
  3. Cada cambio y su evento de bitácora se confirman juntos, o no se confirma ninguno.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pyarrow as pa

APP_VERSION = "0.3.0"
SCHEMA_VERSION = 2
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ROWS = 2_000_000
MAX_COLUMNS = 500
MAX_GROUPS = 100_000  # más categorías agotan la memoria de un equipo modesto
MAX_DIGITS = 38  # precisión máxima de DECIMAL en DuckDB
# Marcas habituales de "dato no disponible": se cuentan aparte de los textos no numéricos.
NOT_AVAILABLE = ("null", "none", "n/a", "na", "n/d", "nd")
ZERO_HASH = "0" * 64

ENCODINGS = {"utf-8-sig": "UTF-8", "cp1252": "Windows-1252 (Excel en español)", "utf-16": "UTF-16"}
DELIMITERS = {",": "Coma  ,", ";": "Punto y coma  ;", "\t": "Tabulador", "|": "Barra  |"}

SCHEMA = (
    """CREATE TABLE projects (
        project_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        created_at_utc TEXT NOT NULL)""",
    """CREATE TABLE files (
        file_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(project_id),
        original_filename TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        ingested_at_utc TEXT NOT NULL,
        source_title TEXT NOT NULL,
        institution TEXT NOT NULL,
        source_url TEXT NOT NULL,
        consulted_on TEXT NOT NULL,
        UNIQUE (project_id, sha256))""",
    # previous_hash UNIQUE: dos eventos nunca pueden colgar del mismo anterior.
    """CREATE TABLE activity_log (
        sequence INTEGER PRIMARY KEY,
        project_id TEXT REFERENCES projects(project_id),
        action TEXT NOT NULL,
        details_json TEXT NOT NULL,
        timestamp_utc TEXT NOT NULL,
        previous_hash TEXT NOT NULL UNIQUE,
        event_hash TEXT NOT NULL UNIQUE)""",
)

SQL_GROUP_SUM = """SELECT g AS categoria,
       COUNT(*) AS registros,
       COUNT(*) FILTER (WHERE e = 'ok') AS sumados,
       COUNT(*) FILTER (WHERE e = 'vacio') AS vacios,
       COUNT(*) FILTER (WHERE e = 'no_disponible') AS no_disponibles,
       COUNT(*) FILTER (WHERE e = 'no_numerico') AS no_numericos,
       CAST(SUM(CAST(v AS DECIMAL(38, {scale}))) AS VARCHAR) AS total
FROM t
GROUP BY g
ORDER BY registros DESC, categoria ASC
LIMIT {limit}"""


class LabError(Exception):
    """Error con un mensaje que se puede mostrar tal cual."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def event_hash(sequence, project_id, action, details_json, timestamp, previous) -> str:
    payload = [sequence, project_id, action, details_json, timestamp, previous]
    return sha256_bytes(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


# --- Lectura estricta de CSV ---------------------------------------------------

@dataclass
class Tabla:
    columnas: list[str]
    filas: list[list[str]]  # siempre texto: "00123" sigue siendo "00123"
    lineas_vacias: int
    renombradas: list[str]


def sugerir_delimitador(data: bytes, encoding: str) -> str:
    """Propone un delimitador mirando solo el encabezado. La elección queda visible y registrada."""
    primera = data[:65536].decode(encoding, errors="replace").split("\n", 1)[0]
    primera = re.sub(r'"[^"]*"', "", primera)
    return max(DELIMITERS, key=primera.count)


def leer_csv(data: bytes, encoding: str, delimiter: str) -> Tabla:
    nombre_codificacion = ENCODINGS.get(encoding, encoding)
    try:
        texto = data.decode(encoding)
    except UnicodeError as exc:
        raise LabError(f"El archivo no es {nombre_codificacion} válido. Prueba otra codificación.") from exc
    if "\x00" in texto:
        raise LabError("Hay bytes nulos: la codificación elegida no es la correcta o no es un CSV.")

    csv.field_size_limit(MAX_UPLOAD_BYTES)
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=delimiter, strict=True)
    encabezado: list[str] | None = None
    filas: list[list[str]] = []
    vacias = 0
    try:
        for fila in lector:
            if not fila:
                vacias += 1
            elif encabezado is None:
                encabezado = fila
                if len(encabezado) > MAX_COLUMNS:
                    raise LabError(f"El archivo tiene más de {MAX_COLUMNS} columnas.")
            elif len(fila) != len(encabezado):
                raise LabError(
                    f"Línea {lector.line_num}: tiene {len(fila)} campos y el encabezado tiene "
                    f"{len(encabezado)}. No se analiza para no perder ni mover datos. Revisa el "
                    "delimitador o la fuente."
                )
            elif len(filas) >= MAX_ROWS:
                raise LabError(f"El archivo tiene más de {MAX_ROWS:,} filas.")
            else:
                filas.append(fila)
    except csv.Error as exc:
        raise LabError(f"CSV mal formado cerca de la línea {lector.line_num}: {exc}") from exc
    if encabezado is None:
        raise LabError("El archivo no tiene encabezado.")

    columnas: list[str] = []
    renombradas: list[str] = []
    for posicion, original in enumerate(encabezado, 1):
        base = original.strip() or f"columna_{posicion}"
        nombre, k = base, 2
        while nombre in columnas:
            nombre, k = f"{base}_{k}", k + 1
        if nombre != original:
            renombradas.append(f"columna {posicion}: {original!r} → {nombre!r}")
        columnas.append(nombre)
    return Tabla(columnas, filas, vacias, renombradas)


# --- Números exactos -----------------------------------------------------------

def parse_numero(texto: str, sep_decimal: str) -> str | None:
    """Número como texto canónico ('-1234.50'), o None si no respeta el formato elegido."""
    miles = "," if sep_decimal == "." else "."
    d, m = re.escape(sep_decimal), re.escape(miles)
    valor = texto.strip()
    if not re.fullmatch(rf"[+-]?(?:[1-9][0-9]{{0,2}}(?:{m}[0-9]{{3}})+|[0-9]+)(?:{d}[0-9]+)?", valor):
        return None
    return valor.lstrip("+").replace(miles, "").replace(sep_decimal, ".")


def agrupar_y_sumar(tabla: Tabla, col_grupo: int, col_valor: int, sep_decimal: str) -> dict:
    if sep_decimal not in (".", ","):
        raise LabError("Indica si el separador decimal es punto o coma.")
    grupos, valores, estados = [], [], []
    no_numericos: list[str] = []
    no_disponibles: set[str] = set()
    interpretados: list[dict] = []
    enteros = escala = 0
    for fila in tabla.filas:
        crudo = fila[col_valor]
        texto = crudo.strip()
        numero = parse_numero(crudo, sep_decimal) if texto else None
        if numero is not None:
            estado = "ok"
        elif not texto:
            estado = "vacio"
        elif texto.casefold() in NOT_AVAILABLE:
            estado = "no_disponible"
            no_disponibles.add(texto)
        else:
            estado = "no_numerico"
        if estado == "ok":
            entero, _, fraccion = numero.lstrip("-").partition(".")
            enteros = max(enteros, len(entero.lstrip("0")))
            escala = max(escala, len(fraccion))
            if len(interpretados) < 5 and ("." in crudo or "," in crudo):
                interpretados.append({"texto": crudo, "numero": numero})
        elif estado == "no_numerico" and len(no_numericos) < 10 and crudo not in no_numericos:
            no_numericos.append(crudo)
        grupos.append(fila[col_grupo])
        valores.append(numero)
        estados.append(estado)
    if enteros + escala > MAX_DIGITS:
        raise LabError(f"Hay valores que necesitan más de {MAX_DIGITS} dígitos: no se puede sumar sin perder exactitud.")

    sql = SQL_GROUP_SUM.format(scale=escala, limit=MAX_GROUPS + 1)
    conn = duckdb.connect(config={"threads": 2, "memory_limit": "1GB"})
    try:
        conn.register("t", pa.table({
            "g": pa.array(grupos, pa.string()),
            "v": pa.array(valores, pa.string()),
            "e": pa.array(estados, pa.string()),
        }))
        cursor = conn.execute(sql)
        columnas = [c[0] for c in cursor.description]
        filas = [list(f) for f in cursor.fetchall()]
    except duckdb.OutOfRangeException as exc:
        raise LabError("La suma supera la capacidad exacta (38 dígitos). No se muestra un resultado aproximado.") from exc
    finally:
        conn.close()
    if len(filas) > MAX_GROUPS:
        raise LabError(f"Hay más de {MAX_GROUPS:,} categorías: elige otra columna para agrupar.")
    return {
        "columnas": columnas,
        "filas": filas,
        "sql": sql,
        "escala": escala,
        "control": {
            "filas_sumadas": estados.count("ok"),
            "filas_vacias": estados.count("vacio"),
            "filas_no_disponibles": estados.count("no_disponible"),
            "marcas_no_disponible": sorted(no_disponibles),
            "filas_no_numericas": estados.count("no_numerico"),
            "ejemplos_no_numericos": no_numericos,
            "ejemplos_interpretados": interpretados,
        },
    }


def resultado_a_csv(columnas: list[str], filas: list[list]) -> bytes:
    """CSV para hoja de cálculo. Neutraliza textos que Excel ejecutaría como fórmula."""

    def seguro(valor) -> str:
        texto = "" if valor is None else str(valor)
        if texto and texto[0] in "=+-@\t\r" and parse_numero(texto, ".") is None:
            return "'" + texto
        return texto

    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\n")
    escritor.writerow(columnas)
    escritor.writerows([[seguro(v) for v in fila] for fila in filas])
    return salida.getvalue().encode("utf-8-sig")


def _escribir_durable(destino: Path, datos: bytes) -> None:
    """Escribe a un archivo parcial, fuerza a disco y renombra de una sola vez."""
    parcial = destino.with_name(destino.name + ".parcial")
    try:
        with open(parcial, "xb") as handle:
            handle.write(datos)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(parcial, 0o400)  # solo lectura: evita cambios accidentales
        os.replace(parcial, destino)
    finally:
        parcial.unlink(missing_ok=True)
    carpeta = os.open(destino.parent, os.O_RDONLY)
    try:
        os.fsync(carpeta)
    finally:
        os.close(carpeta)


# --- Almacén: SQLite + archivos ------------------------------------------------

class Almacen:
    def __init__(self, base: Path | str):
        self.base = Path(base).expanduser().resolve()
        self.db = self.base / "labforense.sqlite3"
        self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._preparar_esquema()
        except sqlite3.DatabaseError as exc:
            raise LabError(f"No se pudo abrir la base de datos ({exc}). No se modifica: "
                           "revisa la carpeta de datos o restaura un respaldo.") from exc

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db, timeout=10, isolation_level=None)  # transacciones explícitas
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        return conn

    @contextmanager
    def _tx(self):
        conn = self._conectar()
        try:
            conn.execute("BEGIN IMMEDIATE")  # toma el turno de escritura antes de leer
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _consultar(self, sql: str, parametros=()) -> list[sqlite3.Row]:
        conn = self._conectar()
        try:
            return conn.execute(sql, parametros).fetchall()
        finally:
            conn.close()

    def _preparar_esquema(self) -> None:
        if self._consultar("PRAGMA user_version")[0][0] == SCHEMA_VERSION:
            return
        with self._tx() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if version or conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise LabError(
                    "La carpeta de datos tiene una base de otra versión (por ejemplo, 0.1 o 0.2 Alpha). "
                    "No se modifica: usa una carpeta vacía."
                )
            for sentencia in SCHEMA:
                conn.execute(sentencia)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        # Se deja el diario clásico (no WAL): SQLite 3.7.0–3.51.2 tiene un fallo raro de corrupción en WAL
        # (https://sqlite.org/howtocorrupt.html) y con un solo usuario WAL no aporta nada.

    def _registrar_evento(self, conn, project_id: str | None, accion: str, detalles: dict) -> None:
        """Solo se llama dentro de _tx(), junto al cambio que describe."""
        ultimo = conn.execute(
            "SELECT sequence, event_hash FROM activity_log ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        numero, anterior = (ultimo["sequence"] + 1, ultimo["event_hash"]) if ultimo else (1, ZERO_HASH)
        detalles_json, momento = canonical_json(detalles), utc_now()
        huella = event_hash(numero, project_id, accion, detalles_json, momento, anterior)
        conn.execute(
            "INSERT INTO activity_log VALUES (?, ?, ?, ?, ?, ?, ?)",
            (numero, project_id, accion, detalles_json, momento, anterior, huella),
        )

    # --- proyectos y archivos ---

    def crear_proyecto(self, nombre: str, descripcion: str = "") -> str:
        nombre = nombre.strip()
        if not nombre:
            raise LabError("Escribe un nombre para la investigación.")
        project_id = uuid.uuid4().hex
        carpeta = self.base / "proyectos" / project_id
        try:
            with self._tx() as conn:
                conn.execute(
                    "INSERT INTO projects VALUES (?, ?, ?, ?)",
                    (project_id, nombre, descripcion.strip(), utc_now()),
                )
                self._registrar_evento(conn, project_id, "PROYECTO_CREADO", {"nombre": nombre})
                for sub in ("raw", "resultados", "manifiestos"):
                    (carpeta / sub).mkdir(parents=True)
        except BaseException:
            shutil.rmtree(carpeta, ignore_errors=True)
            raise
        return project_id

    def proyectos(self) -> list[sqlite3.Row]:
        return self._consultar("SELECT * FROM projects ORDER BY created_at_utc DESC, project_id")

    def archivos(self, project_id: str) -> list[sqlite3.Row]:
        return self._consultar(
            "SELECT * FROM files WHERE project_id = ? ORDER BY ingested_at_utc DESC, file_id", (project_id,)
        )

    def registrar_csv(self, project_id: str, nombre_original: str, datos: bytes, titulo: str = "",
                      institucion: str = "", url: str = "", consultado_el: str = "") -> tuple[bool, str, str]:
        """Devuelve (es_nuevo, mensaje, file_id)."""
        if not datos:
            raise LabError("El archivo está vacío.")
        if len(datos) > MAX_UPLOAD_BYTES:
            raise LabError("El archivo supera el límite de 20 MB.")
        huella = sha256_bytes(datos)
        file_id = uuid.uuid4().hex
        nombre = Path(nombre_original).name
        destino = self.base / "proyectos" / project_id / "raw" / f"{file_id}.csv"
        try:
            with self._tx() as conn:
                if not conn.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone():
                    raise LabError("El proyecto no existe.")
                previo = conn.execute(
                    "SELECT file_id, original_filename FROM files WHERE project_id = ? AND sha256 = ?",
                    (project_id, huella),
                ).fetchone()
                if previo:
                    self._registrar_evento(conn, project_id, "CARGA_DUPLICADA_OMITIDA",
                                           {"sha256": huella, "file_id_existente": previo["file_id"]})
                    return False, f"El mismo contenido ya está registrado como {previo['original_filename']}.", previo["file_id"]
                _escribir_durable(destino, datos)
                if sha256_bytes(destino.read_bytes()) != huella:
                    raise LabError("Lo guardado en disco no coincide con lo recibido.")
                fila = (file_id, project_id, nombre, destino.relative_to(self.base).as_posix(), len(datos),
                        huella, utc_now(), titulo.strip(), institucion.strip(), url.strip(), consultado_el.strip())
                conn.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", fila)
                self._registrar_evento(conn, project_id, "CSV_ADQUIRIDO", {
                    "file_id": file_id, "nombre_original": nombre, "bytes": len(datos), "sha256": huella,
                    "fuente": {"titulo": titulo.strip(), "institucion": institucion.strip(),
                               "url": url.strip(), "consultado_el": consultado_el.strip()},
                })
        except BaseException:
            destino.unlink(missing_ok=True)
            raise
        return True, f"Archivo preservado y registrado. SHA-256: {huella}", file_id

    def leer_verificado(self, file_id: str) -> tuple[sqlite3.Row, bytes]:
        """Lee el original UNA vez y devuelve esos mismos bytes solo si el hash coincide."""
        registros = self._consultar("SELECT * FROM files WHERE file_id = ?", (file_id,))
        if not registros:
            raise LabError("El archivo no está registrado.")
        registro = registros[0]
        ruta = (self.base / registro["relative_path"]).resolve()
        if self.base not in ruta.parents:
            raise LabError("La ruta registrada sale de la carpeta de datos.")
        try:
            datos = ruta.read_bytes()
        except FileNotFoundError as exc:
            raise LabError("ALERTA: el archivo original ya no está en disco.") from exc
        actual = sha256_bytes(datos)
        if actual != registro["sha256"]:
            raise LabError(f"ALERTA DE INTEGRIDAD: el archivo cambió. Registrado {registro['sha256']}, actual {actual}.")
        return registro, datos

    # --- análisis reproducible ---

    def analizar(self, file_id: str, encoding: str, delimiter: str, grupo: str, valor: str, sep_decimal: str) -> dict:
        registro, datos = self.leer_verificado(file_id)
        tabla = leer_csv(datos, encoding, delimiter)
        if grupo not in tabla.columnas or valor not in tabla.columnas:
            raise LabError("La columna elegida no existe en el archivo.")
        r = agrupar_y_sumar(tabla, tabla.columnas.index(grupo), tabla.columnas.index(valor), sep_decimal)
        run_id = uuid.uuid4().hex
        resultado = (canonical_json({"columnas": r["columnas"], "filas": r["filas"]}) + "\n").encode("utf-8")
        manifiesto = {
            "formato": "labforense/analisis/1",
            "run_id": run_id,
            "ejecutado_utc": utc_now(),
            "versiones": {"labforense": APP_VERSION, "python": platform.python_version(),
                          "duckdb": duckdb.__version__, "sqlite": sqlite3.sqlite_version},
            "entrada": {"file_id": file_id, "nombre_original": registro["original_filename"],
                        "sha256": registro["sha256"], "bytes": registro["size_bytes"]},
            "lectura": {"codificacion": encoding, "delimitador": delimiter, "filas": len(tabla.filas),
                        "columnas": tabla.columnas, "columnas_renombradas": tabla.renombradas,
                        "lineas_vacias_omitidas": tabla.lineas_vacias},
            "operacion": {"tipo": "agrupar_y_sumar", "agrupar_por": grupo, "sumar": valor,
                          "separador_decimal": sep_decimal, "escala": r["escala"], "sql": r["sql"]},
            "control": r["control"],
            "resultado": {"sha256": sha256_bytes(resultado), "grupos": len(r["filas"])},
        }
        manifiesto_bytes = (json.dumps(manifiesto, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        carpeta = self.base / "proyectos" / registro["project_id"]
        rutas = (carpeta / "resultados" / f"{run_id}.json", carpeta / "manifiestos" / f"{run_id}.json")
        try:
            with self._tx() as conn:
                for ruta, contenido in zip(rutas, (resultado, manifiesto_bytes)):
                    _escribir_durable(ruta, contenido)
                self._registrar_evento(conn, registro["project_id"], "ANALISIS_EJECUTADO", {
                    "run_id": run_id, "file_id": file_id, "input_sha256": registro["sha256"],
                    "result_sha256": sha256_bytes(resultado), "manifest_sha256": sha256_bytes(manifiesto_bytes),
                })
        except BaseException:
            for ruta in rutas:
                ruta.unlink(missing_ok=True)
            raise
        return {"manifiesto": manifiesto, "columnas": r["columnas"], "filas": r["filas"],
                "resultado_json": resultado, "manifiesto_json": manifiesto_bytes}

    # --- verificación y respaldo ---

    def eventos(self, project_id: str, limite: int = 100) -> list[sqlite3.Row]:
        return self._consultar(
            "SELECT * FROM activity_log WHERE project_id = ? ORDER BY sequence DESC LIMIT ?", (project_id, limite)
        )

    def ancla(self) -> dict:
        """Último eslabón de la bitácora. Guardado fuera del equipo permite detectar recortes."""
        ultimo = self._consultar("SELECT sequence, event_hash FROM activity_log ORDER BY sequence DESC LIMIT 1")
        numero, huella = (ultimo[0]["sequence"], ultimo[0]["event_hash"]) if ultimo else (0, ZERO_HASH)
        return {"sequence": numero, "event_hash": huella, "exportada_utc": utc_now()}

    def exportar_bitacora(self) -> bytes:
        """Todos los campos, para recalcular la cadena sin esta aplicación ni la base de datos."""
        eventos = [dict(f) for f in self._consultar("SELECT * FROM activity_log ORDER BY sequence")]
        documento = {
            "formato": "labforense/bitacora/1",
            "como_verificar": "event_hash = SHA-256 del JSON compacto UTF-8 [sequence, project_id, action, "
                              "details_json, timestamp_utc, previous_hash]; el primer previous_hash son 64 ceros.",
            "eventos": eventos,
        }
        return (json.dumps(documento, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    def verificar_bitacora(self, ancla: dict | None = None) -> tuple[bool, str]:
        filas = self._consultar("SELECT * FROM activity_log ORDER BY sequence")
        anterior = ZERO_HASH
        for esperado, f in enumerate(filas, 1):
            if f["sequence"] != esperado:
                return False, f"Falta el evento n.º {esperado}."
            if f["previous_hash"] != anterior:
                return False, f"El evento {esperado} no enlaza con el anterior."
            calculado = event_hash(f["sequence"], f["project_id"], f["action"], f["details_json"],
                                   f["timestamp_utc"], f["previous_hash"])
            if f["event_hash"] != calculado:
                return False, f"El contenido del evento {esperado} fue modificado."
            anterior = f["event_hash"]
        mensaje = f"Cadena correcta: {len(filas)} eventos."
        if ancla is None:
            return True, mensaje + " Sin ancla no se puede saber si se borraron los últimos."
        numero, huella = ancla.get("sequence"), ancla.get("event_hash")
        if not isinstance(numero, int) or numero < 0 or not isinstance(huella, str):
            raise LabError("El ancla no tiene el formato esperado.")
        real = ZERO_HASH if numero == 0 else (filas[numero - 1]["event_hash"] if numero <= len(filas) else None)
        if real != huella:
            return False, "La bitácora no contiene el evento del ancla: fue recortada o reescrita."
        return True, mensaje + f" Coincide con el ancla del evento {numero}."

    def verificar_archivos(self) -> list[dict]:
        informe: list[dict] = []

        def revisar(tipo: str, nombre: str, ruta: Path, esperado: str) -> None:
            if not ruta.is_file():
                estado = "FALTA"
            else:
                estado = "correcto" if sha256_bytes(ruta.read_bytes()) == esperado else "MODIFICADO"
            informe.append({"tipo": tipo, "nombre": nombre, "estado": estado,
                            "ruta": ruta.relative_to(self.base).as_posix()})

        registrados = set()
        for f in self._consultar("SELECT * FROM files ORDER BY ingested_at_utc, file_id"):
            ruta = self.base / f["relative_path"]
            registrados.add(ruta)
            revisar("original", f["original_filename"], ruta, f["sha256"])
        for ruta in sorted(self.base.glob("proyectos/*/raw/*")):
            if ruta not in registrados:
                informe.append({"tipo": "original", "nombre": ruta.name, "estado": "SIN REGISTRO",
                                "ruta": ruta.relative_to(self.base).as_posix()})
        for f in self._consultar(
            "SELECT project_id, details_json FROM activity_log WHERE action = 'ANALISIS_EJECUTADO' ORDER BY sequence"
        ):
            d = json.loads(f["details_json"])
            for carpeta, clave in (("resultados", "result_sha256"), ("manifiestos", "manifest_sha256")):
                ruta = self.base / "proyectos" / f["project_id"] / carpeta / f"{d['run_id']}.json"
                revisar(carpeta[:-1], ruta.name, ruta, d[clave])
        return informe

    def respaldo_zip(self) -> bytes:
        """Copia coherente de la base (API de respaldo de SQLite) más los archivos y sus hashes."""
        with tempfile.TemporaryDirectory() as tmp:
            copia = Path(tmp) / "labforense.sqlite3"
            origen, destino = self._conectar(), sqlite3.connect(copia)
            try:
                origen.backup(destino)
            finally:
                destino.close()
                origen.close()
            entradas = [("labforense.sqlite3", copia.read_bytes())]
        entradas += [
            (p.relative_to(self.base).as_posix(), p.read_bytes())
            for p in sorted(self.base.glob("proyectos/**/*"))
            if p.is_file() and p.suffix != ".parcial"
        ]
        sumas = "".join(f"{sha256_bytes(datos)}  {nombre}\n" for nombre, datos in entradas)
        salida = io.BytesIO()
        with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
            for nombre, datos in entradas:
                z.writestr(nombre, datos)
            z.writestr("SHA256SUMS", sumas)
        return salida.getvalue()
