"""Pruebas de aceptación: una o más por cada hallazgo de la auditoría de 0.1."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import sys
import threading
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import core  # noqa: E402


@pytest.fixture
def lab(tmp_path):
    return core.Almacen(tmp_path / "datos")


def cargar(lab, contenido: bytes, nombre="datos.csv"):
    pid = lab.crear_proyecto("prueba")
    _, _, fid = lab.registrar_csv(pid, nombre, contenido)
    return pid, fid


def totales(lab, fid, grupo="cat", valor="v", sep=".", delim=",", enc="utf-8-sig"):
    corrida = lab.analizar(fid, enc, delim, grupo, valor, sep)
    return {f[0]: f[-1] for f in corrida["filas"]}, corrida


def fallar(*_a, **_k):
    raise RuntimeError("fallo inyectado")


def raws(lab):
    return list(lab.base.glob("proyectos/*/raw/*"))


# LF-01 / LF-02 -------------------------------------------------------------
def test_lf01_adquisicion_atomica(lab, monkeypatch):
    pid = lab.crear_proyecto("p")
    monkeypatch.setattr(lab, "_registrar_evento", fallar)
    with pytest.raises(RuntimeError):
        lab.registrar_csv(pid, "a.csv", b"id\n1\n")
    assert lab.archivos(pid) == [] and raws(lab) == []


def test_lf02_proyecto_atomico(lab, monkeypatch):
    monkeypatch.setattr(lab, "_registrar_evento", fallar)
    with pytest.raises(RuntimeError):
        lab.crear_proyecto("p")
    assert lab.proyectos() == [] and list(lab.base.glob("proyectos/*")) == []


def test_duplicado_no_crea_copia(lab):
    pid, fid = cargar(lab, b"id\n1\n")
    nuevo, _, mismo = lab.registrar_csv(pid, "otra.csv", b"id\n1\n")
    assert not nuevo and mismo == fid and len(raws(lab)) == 1


# LF-05 / LF-06 -------------------------------------------------------------
def borrar(lab, sql):
    conn = sqlite3.connect(lab.db)
    with conn:
        conn.execute(sql)
    conn.close()


def test_lf05_recorte_detectado_con_ancla(lab):
    for i in range(3):
        lab.crear_proyecto(f"p{i}")
    ancla = lab.ancla()
    assert lab.verificar_bitacora(ancla)[0]
    borrar(lab, "DELETE FROM activity_log WHERE sequence = 3")
    assert lab.verificar_bitacora()[0]  # límite conocido: sin ancla no se ve
    ok, mensaje = lab.verificar_bitacora(ancla)
    assert not ok and "recortada" in mensaje


def test_alteracion_y_borrado_intermedio_detectados(lab):
    for i in range(3):
        lab.crear_proyecto(f"p{i}")
    borrar(lab, "UPDATE activity_log SET action = 'X' WHERE sequence = 2")
    assert "modificado" in lab.verificar_bitacora()[1]
    borrar(lab, "DELETE FROM activity_log WHERE sequence = 2")
    assert not lab.verificar_bitacora()[0]


def test_lf06_escritores_concurrentes(lab):
    errores = []

    def crear(i):
        try:
            core.Almacen(lab.base).crear_proyecto(f"p{i}")
        except Exception as exc:  # pragma: no cover - solo si falla
            errores.append(exc)

    hilos = [threading.Thread(target=crear, args=(i,)) for i in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []
    assert lab.verificar_bitacora() == (True, "Cadena correcta: 20 eventos. Sin ancla no se puede saber si se borraron los últimos.")


# LF-07 ----------------------------------------------------------------------
def test_lf07_manifiesto_reproducible(lab):
    _, fid = cargar(lab, b"cat,v\nb,2\na,1\nb,3\n")
    _, una = totales(lab, fid)
    _, otra = totales(lab, fid)
    m = una["manifiesto"]
    assert m["entrada"]["sha256"] == core.sha256_bytes(b"cat,v\nb,2\na,1\nb,3\n")
    assert m["resultado"]["sha256"] == core.sha256_bytes(una["resultado_json"])
    assert m["resultado"]["sha256"] == otra["manifiesto"]["resultado"]["sha256"]
    assert {"sql", "separador_decimal", "agrupar_por"} <= set(m["operacion"])
    assert m["versiones"]["duckdb"]
    assert all(i["estado"] == "correcto" for i in lab.verificar_archivos())


def test_manifiesto_alterado_se_detecta(lab):
    _, fid = cargar(lab, b"cat,v\na,1\n")
    totales(lab, fid)
    ruta = next(lab.base.glob("proyectos/*/manifiestos/*.json"))
    ruta.chmod(0o600)
    ruta.write_text("{}")
    assert [i["estado"] for i in lab.verificar_archivos()].count("MODIFICADO") == 1


# LF-11 ----------------------------------------------------------------------
def test_lf11a_decimales_exactos(lab):
    _, fid = cargar(lab, b"cat,v\nA,0.1\nA,0.2\nA,0.3\n")
    assert totales(lab, fid)[0] == {"A": "0.6"}


def test_lf11b_entero_grande_exacto(lab):
    _, fid = cargar(lab, b"cat,v\nA,9007199254740993\nA,0\n")
    assert totales(lab, fid)[0] == {"A": "9007199254740993"}


def test_lf11c_no_numericos_contados(lab):
    _, fid = cargar(lab, b"cat,v\nA,1.25\nA,N/D\nA,texto\nA,\nB,NULL\n")
    t, corrida = totales(lab, fid)
    assert t == {"A": "1.25", "B": None}  # sin valores válidos no se inventa un 0
    control = corrida["manifiesto"]["control"]
    assert (control["filas_sumadas"], control["filas_vacias"], control["filas_no_disponibles"],
            control["filas_no_numericas"]) == (1, 1, 2, 1)
    assert control["ejemplos_no_numericos"] == ["texto"] and control["marcas_no_disponible"] == ["N/D", "NULL"]


@pytest.mark.parametrize("texto", ["inf", "nan", "1e308", "1_000", "١٢", "0.500,1", "$5"])
def test_lf11d_formatos_no_admitidos(texto):
    assert core.parse_numero(texto, ".") is None


def test_lf11e_desbordamiento_es_error_no_aproximacion(lab):
    nueves = "9" * 38
    _, fid = cargar(lab, f"cat,v\nA,{nueves}\nA,1\n".encode())
    with pytest.raises(core.LabError, match="38"):
        totales(lab, fid)
    assert list(lab.base.glob("proyectos/*/resultados/*")) == []
    _, fid2 = cargar(lab, f"cat,v\nA,{'9' * 39}\n".encode())
    with pytest.raises(core.LabError, match="38"):
        totales(lab, fid2)


def test_suma_coincide_con_aritmetica_decimal(lab):
    valores = [f"{i * 7919 % 100003}.{i % 997:03d}" for i in range(5000)] + ["-12345.678"]
    _, fid = cargar(lab, ("cat,v\n" + "".join(f"A,{v}\n" for v in valores)).encode())
    assert Decimal(totales(lab, fid)[0]["A"]) == sum(map(Decimal, valores))


# LF-12 ----------------------------------------------------------------------
def test_lf12_empates_con_orden_definido(lab):
    _, fid = cargar(lab, b"cat,v\nz,1\nb,1\na,1\n")
    _, corrida = totales(lab, fid)
    assert [f[0] for f in corrida["filas"]] == ["a", "b", "z"]


# LF-13 ----------------------------------------------------------------------
def test_lf13_cambio_posterior_no_afecta_lo_verificado(lab):
    _, fid = cargar(lab, b"cat,v\nA,10\n")
    _, datos = lab.leer_verificado(fid)
    ruta = raws(lab)[0]
    ruta.chmod(0o600)
    ruta.write_bytes(b"cat,v\nA,999\n")
    assert core.leer_csv(datos, "utf-8-sig", ",").filas == [["A", "10"]]
    with pytest.raises(core.LabError, match="INTEGRIDAD"):
        lab.leer_verificado(fid)


def test_lf13_cambio_justo_antes_de_leer_bloquea(lab, monkeypatch):
    _, fid = cargar(lab, b"cat,v\nA,10\n")
    original = Path.read_bytes

    def modificar_y_leer(ruta):
        if ruta.suffix == ".csv":
            ruta.chmod(0o600)
            ruta.write_bytes(b"cat,v\nA,999\n")
        return original(ruta)

    monkeypatch.setattr(Path, "read_bytes", modificar_y_leer)
    with pytest.raises(core.LabError, match="INTEGRIDAD"):
        totales(lab, fid)


# LF-19 a LF-23 ---------------------------------------------------------------
def test_lf19_almohadilla_es_un_dato():
    t = core.leer_csv(b"id,monto\n#1,10\n2,20\n3,30\n", "utf-8-sig", ",")
    assert len(t.filas) == 3 and t.filas[0] == ["#1", "10"]


@pytest.mark.parametrize("contenido", [
    b"id,monto\n1,10\n2,20,EXTRA\n3,30\n",           # LF-20 fila larga
    b"id,monto,x\n1,10,a\n2,20\n",                    # LF-20 fila corta
    b"Informe de gastos\n\nid,monto\n1,10\n",         # LF-21 preámbulo
    b'id,monto\n1,"sin cerrar\n',                     # comillas abiertas
])
def test_lf20_lf21_se_detienen_con_aviso(contenido):
    with pytest.raises(core.LabError):
        core.leer_csv(contenido, "utf-8-sig", ",")


def test_lf22_excel_en_espanol():
    datos = "cantón;monto\nPiñas;10\n".encode("cp1252")
    with pytest.raises(core.LabError, match="UTF-8"):
        core.leer_csv(datos, "utf-8-sig", ";")
    assert core.sugerir_delimitador(datos, "cp1252") == ";"
    assert core.leer_csv(datos, "cp1252", ";").filas == [["Piñas", "10"]]


def test_lf23_formato_explicito(lab):
    _, fid = cargar(lab, b"cat;v\nA;1.234\nA;2.500,50\n")
    assert totales(lab, fid, sep=",", delim=";")[0] == {"A": "3734.50"}
    assert core.parse_numero("0.500", ",") is None  # no se lee como quinientos
    assert core.parse_numero("12,5", ".") is None


def test_texto_se_conserva():
    t = core.leer_csv(b'\xef\xbb\xbfid,id,nota\n00123,2,"a\nb, ""c"""\n\n', "utf-8-sig", ",")
    assert t.columnas == ["id", "id_2", "nota"] and t.filas == [["00123", "2", 'a\nb, "c"']]
    assert t.lineas_vacias == 1 and t.renombradas


def test_base_danada_no_se_modifica(tmp_path):
    (tmp_path / "labforense.sqlite3").write_bytes(b"esto no es una base de datos" * 100)
    with pytest.raises(core.LabError, match="No se modifica"):
        core.Almacen(tmp_path)
    assert (tmp_path / "labforense.sqlite3").read_bytes() == b"esto no es una base de datos" * 100


def test_apostrofos_se_conservan():
    t = core.leer_csv(b"id,nota\n1,'uno'\n2,'dos'\n", "utf-8-sig", ",")
    assert t.filas == [["1", "'uno'"], ["2", "'dos'"]]


def test_comillas_dobles_lejos_del_inicio():
    datos = b"id,nota\n" + b"".join(b"%d,texto\n" % i for i in range(1500)) + b'9999,"dijo ""hola"", ok"\n'
    assert core.leer_csv(datos, "utf-8-sig", ",").filas[-1] == ["9999", 'dijo "hola", ok']


def test_limites_de_recursos(lab, monkeypatch):
    monkeypatch.setattr(core, "MAX_GROUPS", 2)
    _, fid = cargar(lab, b"cat,v\na,1\nb,1\nc,1\n")
    with pytest.raises(core.LabError, match="categorías"):
        totales(lab, fid)
    monkeypatch.setattr(core, "MAX_ROWS", 2)
    with pytest.raises(core.LabError, match="filas"):
        core.leer_csv(b"a\n1\n2\n3\n", "utf-8-sig", ",")


def test_muestra_de_tu_alpha(lab):
    """Mismo CSV sintético de la 0.2 Alpha: los totales deben ser los esperados en tu fase 3."""
    muestra = (Path(__file__).parent / "datos" / "muestra_sintetica.csv").read_bytes()
    assert core.sha256_bytes(muestra).startswith("0f7fbbf2b234184f")
    _, fid = cargar(lab, muestra)
    t, corrida = totales(lab, fid, grupo="categoria", valor="importe")
    assert t == {"Obras": "0.30", "Servicios": "10000000000000001.30"}
    assert corrida["manifiesto"]["control"]["filas_sumadas"] == 4
    vista = core.leer_csv(muestra, "utf-8-sig", ",")
    assert [f[0] for f in vista.filas[:2]] == ["00123", "00124"]


def test_bitacora_exportada_se_verifica_fuera_de_la_app(lab):
    cargar(lab, b"a\n1\n")
    anterior = "0" * 64
    for e in json.loads(lab.exportar_bitacora())["eventos"]:
        carga = [e[k] for k in ("sequence", "project_id", "action", "details_json", "timestamp_utc", "previous_hash")]
        huella = hashlib.sha256(json.dumps(carga, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        assert e["previous_hash"] == anterior and e["event_hash"] == huella
        anterior = huella
    assert anterior == lab.ancla()["event_hash"]


def test_csv_descargable_neutraliza_formulas():
    texto = core.resultado_a_csv(["c", "t"], [["=1+1", "-5.00"], ["@x", None], ["", "1"]]).decode("utf-8-sig")
    assert texto.splitlines() == ["c,t", "'=1+1,-5.00", "'@x,", ",1"]


# LF-04 / LF-15 ---------------------------------------------------------------
def test_no_toca_una_base_ajena(tmp_path):
    base = tmp_path / "vieja"
    base.mkdir()
    conn = sqlite3.connect(base / "labforense.sqlite3")
    conn.execute("CREATE TABLE projects (x)")
    conn.commit()
    conn.close()
    antes = (base / "labforense.sqlite3").read_bytes()
    with pytest.raises(core.LabError, match="otra versión"):
        core.Almacen(base)
    assert (base / "labforense.sqlite3").read_bytes() == antes


def test_respaldo_se_puede_restaurar(lab, tmp_path):
    _, fid = cargar(lab, b"cat,v\nA,1\n")
    totales(lab, fid)
    ancla = lab.ancla()
    destino = tmp_path / "restaurado"
    with zipfile.ZipFile(io.BytesIO(lab.respaldo_zip())) as z:
        z.extractall(destino)
    for linea in (destino / "SHA256SUMS").read_text().splitlines():
        huella, nombre = linea.split("  ", 1)
        assert core.sha256_bytes((destino / nombre).read_bytes()) == huella
    copia = core.Almacen(destino)
    assert copia.verificar_bitacora(ancla)[0]
    informe = copia.verificar_archivos()
    assert len(informe) == 3 and all(i["estado"] == "correcto" for i in informe)
    assert json.loads(next(destino.glob("proyectos/*/manifiestos/*.json")).read_text())["run_id"]
