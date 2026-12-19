from __future__ import annotations
import re
from .tabular import DataTable, DataError

_BLOCKED=re.compile(r"\b(ATTACH|DETACH|INSTALL|LOAD|COPY|EXPORT|IMPORT|CREATE|INSERT|UPDATE|DELETE|DROP|ALTER|PRAGMA|SET|CALL|EXECUTE|READ_CSV\w*|CSV_SCAN|READ_PARQUET|PARQUET_SCAN|ARROW_SCAN|READ_JSON\w*|JSON_SCAN|GLOB|LIST_FILES|HTTPFS|HTTP_GET|HTTP_POST|SQLITE_SCAN|POSTGRES_SCAN|MYSQL_SCAN|READ_BLOB|READ_TEXT|QUERY_TABLE|QUERY|UNION|INTERSECT|EXCEPT|JOIN|LATERAL|UNNEST|GENERATE_SERIES|RANGE|WINDOW|RANDOM|UUID|CURRENT_TIMESTAMP|CURRENT_DATE|NEXTVAL|REPEAT|STRING_AGG|ARRAY_AGG|LIST|MAP|READ_XLSX)\b",re.I)
_TABLE_REF=re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)",re.I)

def run_readonly_query(table: DataTable, sql: str, max_rows: int=10000) -> dict:
    """Run SELECTs only against an in-memory Arrow table named dataset."""
    if not isinstance(sql,str) or len(sql)>12000: raise DataError("La consulta supera el tamaño permitido.")
    if isinstance(max_rows,bool) or not 1<=int(max_rows)<=10000: raise DataError("El límite de filas debe estar entre 1 y 10 000.")
    text=sql.strip()
    if not re.match(r"^SELECT\b",text,re.I): raise DataError("Solo se permiten consultas SELECT sencillas (sin CTE).")
    if ";" in text or "--" in text or "/*" in text or "*/" in text: raise DataError("No se permiten múltiples sentencias ni comentarios SQL.")
    if _BLOCKED.search(text): raise DataError("La consulta contiene una operación o función no permitida.")
    if re.search(r"\(\s*SELECT\b",text,re.I): raise DataError("No se permiten subconsultas.")
    refs=_TABLE_REF.findall(text)
    if len(refs)!=1 or any(r.casefold()!="dataset" for r in refs): raise DataError("La consulta debe usar una sola tabla: `dataset`. No se permiten JOIN ni acceso a archivos/bases externos.")
    if re.search(r"\bFROM\s+dataset\s*,",text,re.I): raise DataError("No se permiten listas de tablas ni productos cartesianos.")
    try:
        import duckdb
        import pyarrow as pa
    except ImportError as exc: raise DataError("DuckDB y PyArrow deben incluirse en la instalación inicial.") from exc
    if len(table.rows)>250000: raise DataError("La tabla supera el límite de consulta de 250 000 filas.")
    arrow=pa.Table.from_pylist(table.records()) if table.rows else pa.table({c:pa.array([],type=pa.string()) for c in table.columns})
    # Disable external file/network access even if a query evades the text guard.
    con=duckdb.connect(database=":memory:",config={"threads":2,"memory_limit":"512MB","enable_external_access":False})
    try:
        con.register("dataset",arrow)
        query=f"SELECT * FROM ({text}) AS lf_query LIMIT {int(max_rows)}"
        cur=con.execute(query)
        cols=[x[0] for x in cur.description]
        rows=[["" if v is None else str(v) for v in row] for row in cur.fetchall()]
        return {"columns":cols,"rows":rows,"row_count":len(rows),"limit":max_rows,"engine":duckdb.__version__,
                "warning":"SQL de solo lectura sobre una tabla en memoria; no permite consultar el sistema de archivos ni bases externas."}
    except Exception as exc: raise DataError(f"DuckDB rechazó la consulta: {type(exc).__name__}: {exc}") from exc
    finally: con.close()
