from __future__ import annotations
import csv, io, json, math, statistics, tempfile, os, zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any
from .utils import percentile, sha256_file

MAX_ROWS = 250_000
MAX_COLUMNS = 500
MAX_CELLS = 1_000_000

class DataError(ValueError): pass

@dataclass
class DataTable:
    columns: list[str]
    rows: list[list[str]]
    source_format: str
    sheet: str | None = None
    warnings: list[str] | None = None

    def records(self) -> list[dict[str,str]]:
        return [dict(zip(self.columns, row)) for row in self.rows]


def _unique_headers(raw: list[Any]) -> list[str]:
    """Validate headers without silently renaming or inventing column labels."""
    out=[]
    seen=set()
    for i, val in enumerate(raw,1):
        name=str(val).strip() if val is not None else ""
        if not name:
            raise DataError(f"El encabezado de la columna {i} está vacío; corrige una copia derivada del archivo.")
        folded=name.casefold()
        if folded in seen:
            raise DataError(f"Encabezado duplicado (sin distinguir mayúsculas): {name!r}.")
        seen.add(folded)
        out.append(name)
    if not out: raise DataError("No se encontró una fila de encabezados.")
    if len(out)>MAX_COLUMNS: raise DataError(f"El archivo supera el límite de {MAX_COLUMNS} columnas.")
    return out


def _check_cells(rows: int, columns: int) -> None:
    if rows * columns > MAX_CELLS:
        raise DataError(f"La tabla supera el límite operativo de {MAX_CELLS:,} celdas (filas × columnas).")


def read_csv(path: Path, encoding: str="utf-8-sig", delimiter: str=",") -> DataTable:
    if delimiter not in (",",";","\t","|"): raise DataError("Delimitador no permitido.")
    rows=[]
    try:
        with path.open("r",encoding=encoding,newline="") as f:
            reader=csv.reader(f,delimiter=delimiter,strict=True)
            header=None
            for line_no,row in enumerate(reader,1):
                if not row: continue
                if header is None:
                    header=_unique_headers(row); continue
                if len(row)!=len(header):
                    raise DataError(f"Fila/línea {line_no}: {len(row)} campos; se esperaban {len(header)}. No se omite.")
                rows.append(["" if v is None else str(v) for v in row])
                if len(rows)>MAX_ROWS: raise DataError(f"El archivo supera el límite operativo de {MAX_ROWS:,} filas.")
                _check_cells(len(rows),len(header))
    except UnicodeDecodeError as exc: raise DataError(f"La codificación {encoding} no permite leer el archivo.") from exc
    except csv.Error as exc: raise DataError(f"CSV mal formado: {exc}") from exc
    if header is None: raise DataError("CSV sin encabezado.")
    return DataTable(header,rows,"CSV")


def read_xlsx(path: Path, sheet_name: str | None=None) -> DataTable:
    try:
        from openpyxl import load_workbook
    except ImportError as exc: raise DataError("Falta openpyxl. Debe instalarse durante la preparación inicial, no al usar el módulo.") from exc
    try:
        with zipfile.ZipFile(path) as zf:
            infos=zf.infolist()
            if len(infos)>10000 or sum(x.file_size for x in infos)>200*1024*1024:
                raise DataError("El libro XLSX tiene una estructura comprimida excesiva; se bloquea por seguridad.")
            if any(x.file_size and x.compress_size and x.file_size/x.compress_size>200 for x in infos):
                raise DataError("El libro XLSX tiene una relación de compresión sospechosa.")
    except zipfile.BadZipFile as exc: raise DataError("El archivo XLSX no es un ZIP válido.") from exc
    wb=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    try:
        if not wb.sheetnames: raise DataError("El libro XLSX no contiene hojas.")
        name=sheet_name if sheet_name in wb.sheetnames else wb.sheetnames[0]
        ws=wb[name]; warnings=[]; iterator=ws.iter_rows(values_only=False)
        first_cells=next(iterator,None)
        first=[cell.value for cell in first_cells] if first_cells else None
        if first is None: raise DataError("La hoja XLSX está vacía.")
        header=_unique_headers(list(first)); rows=[]
        formula_count=0
        for n,row in enumerate(iterator,2):
            vals=[]
            for cell in row:
                if getattr(cell,"data_type",None)=="f":
                    formula_count+=1
                    vals.append(str(cell.value))  # formula is preserved as text; never calculated/executed
                else:
                    vals.append("" if cell.value is None else str(cell.value))
            if not any(v.strip() for v in vals): continue
            if len(vals)>len(header): raise DataError(f"Fila {n}: tiene más celdas que el encabezado.")
            vals += [""]*(len(header)-len(vals))
            rows.append(vals)
            if len(rows)>MAX_ROWS: raise DataError(f"La hoja supera {MAX_ROWS:,} filas.")
            _check_cells(len(rows),len(header))
        if formula_count:
            warnings.append(f"Se encontraron {formula_count} celdas con fórmulas. Se conservaron como texto; no se ejecutaron ni calcularon.")
        return DataTable(header,rows,"XLSX",name,warnings)
    finally: wb.close()


def list_xlsx_sheets(path: Path) -> list[str]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise DataError("Falta openpyxl; debe incluirse en la instalación inicial.") from exc
    try:
        with zipfile.ZipFile(path) as zf:
            infos=zf.infolist()
            if len(infos)>10000 or sum(x.file_size for x in infos)>200*1024*1024:
                raise DataError("El libro XLSX tiene una estructura comprimida excesiva; se bloquea por seguridad.")
            if any(x.file_size and x.compress_size and x.file_size/x.compress_size>200 for x in infos):
                raise DataError("El libro XLSX tiene una relación de compresión sospechosa.")
    except zipfile.BadZipFile as exc:
        raise DataError("El archivo XLSX no es un ZIP válido.") from exc
    wb=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def _dumps_exact(value: Any) -> str:
    """JSON compacto que conserva los números tal como venían escritos (los lee ``json.loads(parse_float=Decimal)``)."""
    if isinstance(value,Decimal): return str(value)
    if isinstance(value,dict): return "{"+",".join(json.dumps(str(k),ensure_ascii=False)+":"+_dumps_exact(v) for k,v in value.items())+"}"
    if isinstance(value,list): return "["+",".join(_dumps_exact(v) for v in value)+"]"
    return json.dumps(value,ensure_ascii=False)


def _flatten(value: Any, prefix: str="") -> dict[str,str]:
    out={}
    if isinstance(value,dict):
        for k,v in value.items(): out.update(_flatten(v,f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(value,list):
        out[prefix]=_dumps_exact(value)
    else: out[prefix]="" if value is None else str(value)
    return out


def _result_table(obj: dict) -> DataTable | None:
    """Tabla exportada como ``{"columnas": [...], "filas": [[...], ...]}`` (JSON de resultado de la aplicación B).

    Solo se reconoce si las columnas son texto y todas las filas son listas de la misma longitud; si no, se usa la lectura general.
    """
    columns,rows=obj.get("columnas"),obj.get("filas")
    if not (isinstance(columns,list) and columns and isinstance(rows,list) and rows): return None
    if not all(isinstance(c,str) for c in columns): return None
    if not all(isinstance(r,list) and len(r)==len(columns) for r in rows): return None
    if len(rows)>MAX_ROWS: raise DataError(f"JSON supera {MAX_ROWS:,} registros.")
    header=_unique_headers(columns); _check_cells(len(rows),len(header))
    def cell(v: Any) -> str:
        if v is None: return ""
        return _dumps_exact(v) if isinstance(v,(list,dict)) else str(v)
    return DataTable(header,[[cell(v) for v in r] for r in rows],"JSON")


def read_json(path: Path) -> DataTable:
    try: obj=json.loads(path.read_text(encoding="utf-8-sig"),parse_float=Decimal)
    except (UnicodeError,json.JSONDecodeError) as exc: raise DataError(f"JSON inválido: {exc}") from exc
    if isinstance(obj,dict):
        shaped=_result_table(obj)
        if shaped is not None: return shaped
        for key in ("data","records","items","results","eventos"):
            if isinstance(obj.get(key),list): obj=obj[key]; break
        else: obj=[obj]
    if not isinstance(obj,list) or not obj: raise DataError("JSON debe contener un objeto o una lista no vacía de objetos.")
    if not all(isinstance(x,dict) for x in obj): raise DataError("Los elementos de la lista JSON deben ser objetos.")
    flat=[_flatten(x) for x in obj[:MAX_ROWS+1]]
    if len(flat)>MAX_ROWS: raise DataError(f"JSON supera {MAX_ROWS:,} registros.")
    keys=[]
    for item in flat:
        for k in item:
            if k not in keys: keys.append(k)
    header=_unique_headers(keys)
    _check_cells(len(flat),len(header))
    return DataTable(header,[[item.get(k,"") for k in keys] for item in flat],"JSON")


def read_parquet(path: Path) -> DataTable:
    try: import duckdb
    except ImportError as exc: raise DataError("DuckDB no está instalado. La instalación inicial debe incluirlo.") from exc
    con=duckdb.connect(database=":memory:",config={"threads":2,"memory_limit":"512MB"})
    try:
        # Path is passed as a bound parameter; no user text is interpolated into SQL.
        cur=con.execute("SELECT * FROM read_parquet(?) LIMIT ?",[str(path),MAX_ROWS+1])
        cols=[d[0] for d in cur.description]
        if len(cols)>MAX_COLUMNS: raise DataError(f"Parquet supera {MAX_COLUMNS} columnas.")
        # Fetch one extra row only to detect the row cap; refuse large products before materializing.
        rows=cur.fetchmany(MAX_ROWS+1)
        if len(rows)>MAX_ROWS: raise DataError(f"Parquet supera {MAX_ROWS:,} filas.")
        _check_cells(len(rows),len(cols))
        return DataTable(_unique_headers(cols),[["" if v is None else str(v) for v in row] for row in rows],"Parquet")
    except Exception as exc:
        if isinstance(exc,DataError): raise
        raise DataError(f"No se pudo leer Parquet: {type(exc).__name__}: {exc}") from exc
    finally: con.close()


def load_table(path: Path, extension: str, encoding: str="utf-8-sig", delimiter: str=",", sheet_name: str | None=None) -> DataTable:
    ext=extension.lower()
    if ext==".csv": return read_csv(path,encoding,delimiter)
    if ext==".xlsx": return read_xlsx(path,sheet_name)
    if ext==".json": return read_json(path)
    if ext==".parquet": return read_parquet(path)
    raise DataError("El archivo no es tabular: CSV, XLSX, JSON o Parquet.")


def parse_decimal(value: Any, decimal_sep: str=".", thousands_sep: str="", allow_currency: bool=False, allow_percent: bool=False, allow_scientific: bool=False) -> Decimal | None:
    """Strict, opt-in numeric parser. It never guesses locale or silently strips symbols."""
    import re
    if decimal_sep not in (".",",") or thousands_sep not in ("", ".", ",", " ", "'", "’") or thousands_sep==decimal_sep:
        raise DataError("Perfil numérico incoherente: separadores decimal y de miles deben ser distintos.")
    if value is None: return None
    raw=str(value).strip()
    if not raw or raw.casefold() in {"na","n/a","n/d","nd","null","none","nan"}: return None

    # Currency is accepted only as a single leading symbol (optionally after a sign).
    symbols=("$","€","£")
    symbol_count=sum(raw.count(sym) for sym in symbols)
    if symbol_count:
        if not allow_currency:
            raise DataError("Se encontró un símbolo monetario; active explícitamente su interpretación.")
        if symbol_count!=1:
            raise DataError("Solo se admite un símbolo monetario al inicio del valor.")
        for sym in symbols:
            if sym in raw:
                if raw.startswith(sym): raw=raw[len(sym):].strip()
                elif raw.startswith(('+','-')) and raw[1:].lstrip().startswith(sym):
                    sign=raw[0]; raw=sign+raw[1:].lstrip()[len(sym):].strip()
                else:
                    raise DataError("El símbolo monetario debe aparecer al inicio del valor.")
                break

    is_percent=raw.endswith("%")
    if is_percent:
        if not allow_percent: raise DataError("Se encontró un porcentaje; active explícitamente su interpretación.")
        raw=raw[:-1].strip()
        if "%" in raw: raise DataError("Porcentaje mal formado.")

    negative=False
    if raw.startswith("(") or raw.endswith(")"):
        if not (raw.startswith("(") and raw.endswith(")")):
            raise DataError("Paréntesis negativos mal formados.")
        negative=True; raw=raw[1:-1].strip()
        if raw.startswith(('+','-')): raise DataError("No combine paréntesis negativos y signo explícito.")
    if not raw: raise DataError("Valor numérico vacío.")
    if ("e" in raw.casefold()) and not allow_scientific:
        raise DataError("La notación científica requiere habilitación explícita.")

    exponent=""
    exp_match=re.search(r"[eE]",raw)
    if exp_match:
        if not allow_scientific: raise DataError("La notación científica requiere habilitación explícita.")
        if re.search(r"[eE].*[eE]",raw): raise DataError("Notación científica mal formada.")
        mantissa, exponent=raw[:exp_match.start()], raw[exp_match.start():]
        if not re.fullmatch(r"[eE][+-]?\d+",exponent): raise DataError("Exponente científico inválido.")
    else:
        mantissa=raw

    sign=""
    if mantissa.startswith(('+','-')):
        sign=mantissa[0]; mantissa=mantissa[1:]
    if not mantissa: raise DataError(f"Formato numérico no reconocido: {value!r}")
    if mantissa.count(decimal_sep)>1: raise DataError("Hay más de un separador decimal.")
    if decimal_sep in mantissa:
        integer_part,fraction=mantissa.split(decimal_sep,1)
        if not fraction and not integer_part: raise DataError(f"Formato numérico no reconocido: {value!r}")
    else:
        integer_part,fraction=mantissa,""

    if thousands_sep and thousands_sep in fraction:
        raise DataError("El separador de miles no puede aparecer en la parte decimal.")
    if thousands_sep and thousands_sep in integer_part:
        groups=integer_part.split(thousands_sep)
        if not (1<=len(groups[0])<=3 and groups[0].isdigit() and all(len(g)==3 and g.isdigit() for g in groups[1:])):
            raise DataError(f"Agrupación de miles inválida: {value!r}")
        integer_part="".join(groups)
    elif thousands_sep and thousands_sep in raw:
        raise DataError("Separador de miles fuera de la parte entera.")

    if integer_part and not integer_part.isdigit(): raise DataError(f"Formato numérico no reconocido: {value!r}")
    if fraction and not fraction.isdigit(): raise DataError(f"Formato numérico no reconocido: {value!r}")
    if not integer_part and not fraction: raise DataError(f"Formato numérico no reconocido: {value!r}")
    canonical=(sign+(integer_part or "0")+(("."+fraction) if decimal_sep in mantissa else "" )+exponent)
    try: num=Decimal(canonical)
    except InvalidOperation as exc: raise DataError(f"Número inválido: {value!r}") from exc
    if not num.is_finite(): raise DataError("No se admiten NaN o infinito.")
    tup=num.as_tuple(); digits=len(tup.digits); scale=max(0,-tup.exponent)
    if digits>38 or scale>18 or num.adjusted()>37:
        raise DataError("El valor supera la política decimal: máximo 38 dígitos, 18 decimales y magnitud 10^38.")
    if negative: num=-num.copy_abs()
    if is_percent:
        # Decimal's default context is 28 digits; retain the parser's 38-digit policy.
        with localcontext() as context:
            context.prec=50
            num=num/Decimal(100)
    return num


def _numeric_column(values: list[str], decimal_sep: str, thousands_sep: str) -> list[Decimal]:
    out=[]
    for value in values:
        if str(value).strip() in ("","NA","N/A","N/D","null","none"): continue
        try:
            v=parse_decimal(value,decimal_sep,thousands_sep)
            if v is not None: out.append(v)
        except DataError: continue
    return out


def profile_table(table: DataTable, decimal_sep: str=".", thousands_sep: str="") -> dict:
    n=len(table.rows); columns=[]
    for idx,name in enumerate(table.columns):
        vals=[r[idx] for r in table.rows]
        nonblank=[v for v in vals if str(v).strip()]
        uniq=len(set(vals)); nums=_numeric_column(vals,decimal_sep,thousands_sep)
        ratio=(len(nums)/len(nonblank)) if nonblank else 0.0
        if nonblank and ratio>=0.95: apparent="numérico (según perfil elegido)"
        elif nonblank and uniq<=max(20,int(n*0.05)): apparent="categórico probable"
        else: apparent="texto/mixto"
        freq={}
        for v in vals:
            if v.strip(): freq[v]=freq.get(v,0)+1
        top=sorted(freq.items(),key=lambda x:(-x[1],x[0]))[:5]
        numeric_summary=None
        if nums:
            f=[float(x) for x in nums]
            numeric_summary={"count":len(nums),"min":str(min(nums)),"max":str(max(nums)),"mean":statistics.fmean(f),
                             "median":statistics.median(f),"stdev":statistics.stdev(f) if len(f)>1 else 0.0,
                             "p5":percentile(f,.05),"p25":percentile(f,.25),"p75":percentile(f,.75),"p95":percentile(f,.95)}
        columns.append({"name":name,"null_or_empty":n-len(nonblank),"unique":uniq,"apparent_type":apparent,
                        "numeric_valid":len(nums),"numeric_invalid":len(nonblank)-len(nums),"top_values":top,"numeric":numeric_summary})
    dup_count=n-len({tuple(r) for r in table.rows})
    return {"rows":n,"columns":len(table.columns),"duplicate_rows":dup_count,"column_profiles":columns,
            "source_format":table.source_format,"sheet":table.sheet}


def load_and_profile_verified(path: Path, expected_sha256: str, extension: str, encoding: str="utf-8-sig",
                              delimiter: str=",", sheet_name: str | None=None,
                              decimal_sep: str=".", thousands_sep: str="") -> tuple[DataTable,dict]:
    """Parse/profile only a file whose bytes match the expected hash before and after the operation."""
    path=Path(path)
    if sha256_file(path)!=expected_sha256:
        raise DataError("El archivo cambió antes del análisis; se bloquea la lectura.")
    table=load_table(path,extension,encoding,delimiter,sheet_name)
    profile=profile_table(table,decimal_sep,thousands_sep)
    if sha256_file(path)!=expected_sha256:
        raise DataError("El archivo cambió durante el análisis; el resultado se descarta.")
    return table,profile


def pearson(x: list[float], y: list[float]) -> float:
    if len(x)!=len(y) or len(x)<2: raise DataError("Se necesitan al menos dos pares de observaciones.")
    if any(not math.isfinite(float(v)) for v in x) or any(not math.isfinite(float(v)) for v in y):
        raise DataError("Las variables contienen valores no finitos.")
    mx=statistics.fmean(x); my=statistics.fmean(y)
    dx=[v-mx for v in x]; dy=[v-my for v in y]
    denom=math.sqrt(sum(v*v for v in dx)*sum(v*v for v in dy))
    if denom==0: raise DataError("Correlación indefinida: una variable no tiene variación.")
    return sum(a*b for a,b in zip(dx,dy))/denom


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    max_iter=200; eps=3e-14; fpmin=1e-300
    qab=a+b; qap=a+1.0; qam=a-1.0
    c=1.0; d=1.0-qab*x/qap
    if abs(d)<fpmin: d=fpmin
    d=1.0/d; h=d
    for m in range(1,max_iter+1):
        m2=2*m
        aa=m*(b-m)*x/((qam+m2)*(a+m2))
        d=1.0+aa*d
        if abs(d)<fpmin: d=fpmin
        c=1.0+aa/c
        if abs(c)<fpmin: c=fpmin
        d=1.0/d; h*=d*c
        aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2))
        d=1.0+aa*d
        if abs(d)<fpmin: d=fpmin
        c=1.0+aa/c
        if abs(c)<fpmin: c=fpmin
        d=1.0/d; delta=d*c; h*=delta
        if abs(delta-1.0)<eps: break
    return h

def _regularized_beta(x: float, a: float, b: float) -> float:
    if x<=0: return 0.0
    if x>=1: return 1.0
    bt=math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log1p(-x))
    if x<(a+1)/(a+b+2): return bt*_beta_continued_fraction(a,b,x)/a
    return 1-bt*_beta_continued_fraction(b,a,1-x)/b

def pearson_significance(x: list[float], y: list[float]) -> dict:
    r=pearson(x,y); n=len(x)
    if n<3: raise DataError("Se necesitan al menos 3 pares para evaluar significación de Pearson.")
    if abs(r)>=1: t=None; p=0.0
    else:
        df=n-2; t=r*math.sqrt(df/(1-r*r)); p=_regularized_beta(df/(df+t*t),df/2,0.5)
    return {"r":r,"n":n,"degrees_of_freedom":n-2,"t_statistic":t,"p_value_two_tailed":p,
            "warning":"El p-valor no es la probabilidad de que una hipótesis sea verdadera. Su validez depende de independencia y supuestos de distribución; no demuestra causalidad."}


def welch_t_test(group_a: list[float], group_b: list[float]) -> dict:
    """Welch independent-samples t-test; assumptions are reported, never inferred as satisfied."""
    for label,values in (("A",group_a),("B",group_b)):
        if not isinstance(values,list) or len(values)<2:
            raise DataError(f"El grupo {label} necesita al menos dos observaciones válidas.")
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(float(v)) for v in values):
            raise DataError(f"El grupo {label} contiene valores no numéricos o no finitos.")
    n1,n2=len(group_a),len(group_b)
    m1,m2=statistics.fmean(group_a),statistics.fmean(group_b)
    v1,v2=statistics.variance(group_a),statistics.variance(group_b)
    a=v1/n1; b=v2/n2; se2=a+b
    if se2<=0:
        raise DataError("La prueba de Welch no está definida: ambos grupos carecen de variación.")
    t=(m1-m2)/math.sqrt(se2)
    denominator=(a*a/(n1-1))+(b*b/(n2-1))
    if denominator<=0: raise DataError("No se pudo estimar los grados de libertad de Welch.")
    df=(se2*se2)/denominator
    p=_regularized_beta(df/(df+t*t),df/2,0.5)
    return {"test":"Welch two-sample t-test","n_group_a":n1,"n_group_b":n2,
            "mean_group_a":m1,"mean_group_b":m2,"mean_difference_a_minus_b":m1-m2,
            "variance_group_a":v1,"variance_group_b":v2,"t_statistic":t,
            "degrees_of_freedom_welch":df,"p_value_two_tailed":p,
            "warning":"Prueba bilateral de diferencia de medias. Requiere grupos independientes y muestreo adecuado; con muestras pequeñas la normalidad aproximada importa. No demuestra causalidad ni prueba que las medias sean iguales cuando p no es significativo."}

def linear_regression(x: list[float], y: list[float]) -> dict:
    r=pearson(x,y); mx=statistics.fmean(x); my=statistics.fmean(y)
    sxx=sum((v-mx)**2 for v in x)
    if sxx==0: raise DataError("Regresión indefinida: predictor constante.")
    slope=sum((a-mx)*(b-my) for a,b in zip(x,y))/sxx
    intercept=my-slope*mx
    pred=[intercept+slope*v for v in x]
    ss_res=sum((a-b)**2 for a,b in zip(y,pred)); ss_tot=sum((v-my)**2 for v in y)
    return {"n":len(x),"slope":slope,"intercept":intercept,"r":r,"r_squared":1-ss_res/ss_tot if ss_tot else None,
            "rmse":math.sqrt(ss_res/len(x)),"warning":"Asociación lineal; no demuestra causalidad ni valida supuestos automáticamente."}


def compare_tables(left: DataTable, right: DataTable, key: str) -> dict:
    if key not in left.columns or key not in right.columns: raise DataError("La clave debe existir en ambos archivos.")
    li=left.columns.index(key); ri=right.columns.index(key)
    lmap={r[li]:r for r in left.rows}; rmap={r[ri]:r for r in right.rows}
    if len(lmap)!=len(left.rows) or len(rmap)!=len(right.rows): raise DataError("La clave no es única en ambos archivos; no se puede comparar sin ambigüedad.")
    common=set(lmap)&set(rmap); new=set(rmap)-set(lmap); deleted=set(lmap)-set(rmap)
    fields=sorted((set(left.columns)&set(right.columns))-{key})
    changed=[]
    for k in sorted(common):
        diffs=[f for f in fields if lmap[k][left.columns.index(f)]!=rmap[k][right.columns.index(f)]]
        if diffs: changed.append({"key":k,"fields":diffs})
    return {"new_rows":len(new),"deleted_rows":len(deleted),"common_rows":len(common),"changed_rows":len(changed),"changes":changed[:100],
            "keys_new":sorted(new)[:100],"keys_deleted":sorted(deleted)[:100],"common_fields_compared":fields}

def aggregate_decimal(table: DataTable, group_column: str, value_column: str, decimal_sep: str, thousands_sep: str="", allow_currency: bool=False, allow_percent: bool=False, allow_scientific: bool=False) -> dict:
    if group_column not in table.columns or value_column not in table.columns or group_column==value_column:
        raise DataError("Selecciona dos columnas distintas y existentes.")
    gi,vi=table.columns.index(group_column),table.columns.index(value_column)
    groups={}; counts={"valid":0,"empty":0,"invalid":0,"not_available":0}; examples=[]
    # 38 significant digits per value plus up to 6 digits from the 250,000-row cap.
    # Keep margin so exact monetary sums do not fall back to Decimal's 28-digit default.
    with localcontext() as context:
        context.prec=50
        for row in table.rows:
            raw=row[vi]; key=row[gi] or "(sin valor)"; state="valid"; number=None
            if not str(raw).strip(): state="empty"
            elif str(raw).strip().casefold() in {"na","n/a","n/d","nd","null","none"}: state="not_available"
            else:
                try: number=parse_decimal(raw,decimal_sep,thousands_sep,allow_currency,allow_percent,allow_scientific)
                except DataError:
                    state="invalid"
                    if len(examples)<10 and raw not in examples: examples.append(raw)
            counts[state]+=1
            if key not in groups: groups[key]={"records":0,"valid":0,"sum":Decimal(0)}
            groups[key]["records"]+=1
            if state=="valid" and number is not None:
                groups[key]["valid"]+=1; groups[key]["sum"]+=number
    results=[{"category":k,"records":v["records"],"valid":v["valid"],"sum_exact":format(v["sum"],"f")} for k,v in sorted(groups.items(),key=lambda x:(-x[1]["records"],x[0]))]
    return {"groups":results,"counts":counts,"invalid_examples":examples,"decimal_separator":decimal_sep,"thousands_separator":thousands_sep,"allow_currency":allow_currency,"allow_percent":allow_percent,"allow_scientific":allow_scientific,
            "warning":"Los valores nulos y no válidos se cuentan por separado y no se suman. Compruebe que el perfil numérico seleccionado corresponde a la fuente."}
