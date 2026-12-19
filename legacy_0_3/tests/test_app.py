"""Recorrido de la interfaz con el simulador oficial de Streamlit (sin navegador)."""
from __future__ import annotations

import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "app"))
import core  # noqa: E402


def abrir(monkeypatch, datos: Path) -> AppTest:
    monkeypatch.setenv("LABFORENSE_DATA", str(datos))
    return AppTest.from_file(str(RAIZ / "app" / "main.py"), default_timeout=60).run()


def boton(at: AppTest, etiqueta: str):
    return next(b for b in at.button if b.label == etiqueta)


def test_recorrido_completo(monkeypatch, tmp_path):
    datos = tmp_path / "datos"
    at = abrir(monkeypatch, datos)
    at.sidebar.text_input[0].set_value("Gastos 2026")
    boton(at, "Crear investigación").click().run()
    assert not at.exception

    lab = core.Almacen(datos)
    pid = lab.proyectos()[0]["project_id"]
    lab.registrar_csv(pid, "g.csv", "cantón;monto\nPiñas;1.234,50\nPiñas;0,10\nZaruma;N/D\nZaruma;abc\n".encode("utf-8"))

    at.sidebar.radio[0].set_value("Analizar CSV").run()
    assert not at.exception
    assert [m.value for m in at.metric] == ["4", "2", "0"]
    assert boton(at, "Calcular y guardar manifiesto").disabled  # exige elegir el separador
    next(r for r in at.radio if r.label.startswith("Separador")).set_value(",").run()
    assert boton(at, "Calcular y guardar manifiesto").disabled  # y también las columnas
    next(s for s in at.selectbox if s.label == "Agrupar por").set_value("cantón").run()
    next(s for s in at.selectbox if s.label == "Sumar la columna").set_value("monto").run()
    boton(at, "Calcular y guardar manifiesto").click().run()
    assert not at.exception
    tabla = at.dataframe[-1].value
    assert dict(zip(tabla["categoria"], tabla["total"])) == {"Piñas": "1234.60", "Zaruma": "—"}
    assert any("NO se sumaron" in w.value and "abc" in w.value for w in at.warning)
    assert any("no disponible (N/D)" in i.value for i in at.info)

    at.sidebar.radio[0].set_value("Bitácora").run()
    boton(at, "Verificar bitácora").click().run()
    assert any("Cadena correcta: 3 eventos" in s.value for s in at.success)

    at.sidebar.radio[0].set_value("Diagnóstico").run()
    boton(at, "Verificar todos los archivos").click().run()
    assert any("3 elemento(s) correctos" in s.value for s in at.success)
    boton(at, "Preparar respaldo").click().run()
    assert not at.exception


def test_alerta_si_el_original_cambia(monkeypatch, tmp_path):
    datos = tmp_path / "datos"
    lab = core.Almacen(datos)
    pid = lab.crear_proyecto("p")
    lab.registrar_csv(pid, "a.csv", b"a,b\n1,2\n")
    ruta = next(datos.glob("proyectos/*/raw/*.csv"))
    ruta.chmod(0o600)
    ruta.write_bytes(b"a,b\n1,3\n")
    at = abrir(monkeypatch, datos)
    at.sidebar.radio[0].set_value("Analizar CSV").run()
    assert not at.exception
    assert any("ALERTA DE INTEGRIDAD" in e.value for e in at.error)
    assert len(at.dataframe) == 0
