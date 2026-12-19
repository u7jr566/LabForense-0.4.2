"""Interfaz de LabForense 0.3. La lógica está en core.py."""
from __future__ import annotations

import json
import os
import platform
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import duckdb  # noqa: E402
import streamlit as st  # noqa: E402

import core  # noqa: E402

DATA_DIR = os.environ.get("LABFORENSE_DATA") or Path(__file__).resolve().parents[1] / "datos"
DECIMALES = {".": "Punto:  1,234.50", ",": "Coma:  1.234,50"}


def pagina_resumen(lab: core.Almacen, proyecto) -> None:
    st.subheader(proyecto["name"])
    st.write(proyecto["description"] or "Sin descripción registrada.")
    archivos = lab.archivos(proyecto["project_id"])
    c1, c2 = st.columns(2)
    c1.metric("Archivos registrados", len(archivos))
    c2.metric("Tamaño acumulado", f"{sum(a['size_bytes'] for a in archivos) / 1_048_576:.2f} MB")
    if archivos:
        st.dataframe([{
            "Archivo": a["original_filename"], "Bytes": a["size_bytes"], "SHA-256": a["sha256"],
            "Registrado (UTC)": a["ingested_at_utc"], "Fuente": a["source_title"],
            "Institución": a["institution"], "URL": a["source_url"], "Consultado el": a["consulted_on"],
        } for a in archivos], hide_index=True, width="stretch")


def pagina_importar(lab: core.Almacen, project_id: str) -> None:
    st.subheader("Adquirir un archivo CSV")
    st.caption("El original se guarda tal cual, en solo lectura. No se transforma ni se sobrescribe.")
    subido = st.file_uploader("Archivo CSV (máximo 20 MB)", type=["csv"])
    titulo = st.text_input("Título de la fuente (opcional)")
    institucion = st.text_input("Institución o autor (opcional)")
    url = st.text_input("URL de origen (opcional)")
    consultado = st.text_input("Fecha en que consultaste la fuente (opcional)", placeholder="2026-12-12")
    if st.button("Preservar y registrar CSV", type="primary", disabled=subido is None):
        nuevo, mensaje, _ = lab.registrar_csv(
            project_id, subido.name, subido.getvalue(), titulo, institucion, url, consultado
        )
        (st.success if nuevo else st.warning)(mensaje)


def pagina_analizar(lab: core.Almacen, project_id: str) -> None:
    st.subheader("Analizar un archivo registrado")
    archivos = {a["file_id"]: a for a in lab.archivos(project_id)}
    if not archivos:
        st.caption("Primero registra un CSV en «Adquirir CSV».")
        return
    fid = st.selectbox("Archivo", list(archivos), format_func=lambda k: archivos[k]["original_filename"])
    c1, c2 = st.columns(2)
    codificacion = c1.selectbox("Codificación", list(core.ENCODINGS), format_func=core.ENCODINGS.get,
                                key=f"enc_{fid}")
    _, datos = lab.leer_verificado(fid)
    sugerido = core.sugerir_delimitador(datos, codificacion)
    delimitador = c2.selectbox("Delimitador", list(core.DELIMITERS), format_func=core.DELIMITERS.get,
                               index=list(core.DELIMITERS).index(sugerido), key=f"del_{fid}_{codificacion}")
    tabla = core.leer_csv(datos, codificacion, delimitador)

    st.success("Integridad verificada: se analiza la misma copia en memoria cuyo SHA-256 coincide.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Filas", len(tabla.filas))
    c2.metric("Columnas", len(tabla.columnas))
    c3.metric("Líneas vacías omitidas", tabla.lineas_vacias)
    if tabla.renombradas:
        st.warning("Se ajustaron nombres de columnas: " + "; ".join(tabla.renombradas))
    st.markdown("#### Vista previa (primeras 50 filas, como texto)")
    st.dataframe([dict(zip(tabla.columnas, f)) for f in tabla.filas[:50]], hide_index=True, width="stretch")

    st.markdown("#### Agrupar y sumar, sin redondeos")
    c1, c2 = st.columns(2)
    grupo = c1.selectbox("Agrupar por", tabla.columnas, index=None, placeholder="Elige una columna",
                         key=f"grupo_{fid}")
    valor = c2.selectbox("Sumar la columna", tabla.columnas, index=None, placeholder="Elige una columna",
                         key=f"valor_{fid}")
    separador = st.radio("Separador decimal de este archivo (no se adivina)", list(DECIMALES),
                         index=None, format_func=DECIMALES.get, horizontal=True, key=f"dec_{fid}")
    parametros = (fid, codificacion, delimitador, grupo, valor, separador)
    if st.button("Calcular y guardar manifiesto", type="primary", disabled=None in (grupo, valor, separador)):
        st.session_state["corrida"] = (parametros, lab.analizar(*parametros))
    guardada = st.session_state.get("corrida")
    if guardada and guardada[0] == parametros:
        mostrar_corrida(guardada[1])


def mostrar_corrida(corrida: dict) -> None:
    manifiesto = corrida["manifiesto"]
    control, run = manifiesto["control"], manifiesto["run_id"][:8]
    if control["filas_no_numericas"]:
        st.warning(f"{control['filas_no_numericas']} valor(es) no respetan el formato elegido y NO se sumaron. "
                   "Ejemplos: " + ", ".join(repr(v) for v in control["ejemplos_no_numericos"]))
    if control["filas_vacias"] or control["filas_no_disponibles"]:
        marcas = ", ".join(control["marcas_no_disponible"]) or "ninguna"
        st.info(f"Sin dato en la columna sumada: {control['filas_vacias']} vacía(s) y "
                f"{control['filas_no_disponibles']} marcada(s) como no disponible ({marcas}).")
    if control["ejemplos_interpretados"]:
        st.caption("Así se interpretaron algunos valores: " + " · ".join(
            f"{e['texto']!r} = {e['numero']}" for e in control["ejemplos_interpretados"]))
    filas = corrida["filas"]
    st.dataframe(
        [{n: ("—" if v is None else str(v)) for n, v in zip(corrida["columnas"], f)} for f in filas[:100]],
        hide_index=True, width="stretch",
    )
    if len(filas) > 100:
        st.caption(f"Se muestran 100 de {len(filas)} grupos; las descargas incluyen todos.")
    st.caption(f"SHA-256 del resultado: {manifiesto['resultado']['sha256']}")
    c1, c2, c3 = st.columns(3)
    c1.download_button("Resultado CSV", core.resultado_a_csv(corrida["columnas"], filas),
                       f"resultado_{run}.csv", "text/csv", on_click="ignore")
    c2.download_button("Resultado JSON", corrida["resultado_json"], f"resultado_{run}.json",
                       "application/json", on_click="ignore")
    c3.download_button("Manifiesto", corrida["manifiesto_json"], f"manifiesto_{run}.json",
                       "application/json", on_click="ignore")


def pagina_bitacora(lab: core.Almacen, project_id: str) -> None:
    st.subheader("Bitácora de operaciones")
    ancla = lab.ancla()
    st.code(f"Último evento: {ancla['sequence']}\nHash: {ancla['event_hash']}", language=None)
    st.download_button("Descargar bitácora completa", lab.exportar_bitacora(), "bitacora_labforense.json",
                       "application/json", on_click="ignore")
    st.download_button("Descargar ancla", json.dumps(ancla, indent=2), f"ancla_{ancla['sequence']}.json",
                       "application/json", on_click="ignore")
    st.caption("Guarda el ancla FUERA de este equipo (correo, memoria USB, papel). "
               "Es lo que permite detectar que se borraron los últimos eventos.")
    previa = st.file_uploader("Comparar con un ancla guardada (opcional)", type=["json"])
    if st.button("Verificar bitácora", type="primary"):
        try:
            comparar = json.loads(previa.getvalue()) if previa else None
            if previa and not isinstance(comparar, dict):
                raise ValueError
        except ValueError:
            st.error("El ancla no es un JSON válido.")
        else:
            correcta, mensaje = lab.verificar_bitacora(comparar)
            (st.success if correcta else st.error)(mensaje)
    eventos = lab.eventos(project_id)
    if eventos:
        st.dataframe([{
            "N.º": e["sequence"], "Operación": e["action"], "Fecha UTC": e["timestamp_utc"],
            "Detalles": e["details_json"], "Hash": e["event_hash"],
        } for e in eventos], hide_index=True, width="stretch")


def pagina_diagnostico(lab: core.Almacen) -> None:
    st.subheader("Diagnóstico, integridad y respaldo")
    st.code(f"Python {platform.python_version()} · Streamlit {st.__version__} · DuckDB {duckdb.__version__} · "
            f"SQLite {sqlite3.sqlite_version}\nDatos: {lab.base}", language=None)
    if st.button("Verificar todos los archivos", type="primary"):
        informe = lab.verificar_archivos()
        malos = [i for i in informe if i["estado"] != "correcto"]
        if not informe:
            st.info("Todavía no hay archivos que verificar.")
        elif malos:
            st.error(f"{len(malos)} elemento(s) con problemas.")
        else:
            st.success(f"{len(informe)} elemento(s) correctos.")
        if informe:
            st.dataframe(informe, hide_index=True, width="stretch")
    if st.button("Preparar respaldo"):
        st.session_state["respaldo"] = (core.utc_now()[:19].replace(":", ""), lab.respaldo_zip())
    if "respaldo" in st.session_state:
        momento, contenido = st.session_state["respaldo"]
        st.download_button("Descargar respaldo (ZIP)", contenido, f"respaldo_labforense_{momento}.zip",
                           "application/zip", on_click="ignore")
        st.caption("Contiene datos de tus investigaciones y no está cifrado. Guárdalo en un lugar protegido.")


def main() -> None:
    st.set_page_config(page_title="LabForense 0.3", page_icon="🔎", layout="wide")
    st.title("🔎 LabForense")
    st.caption(f"Versión {core.APP_VERSION} · análisis de CSV con trazabilidad. "
               "No certifica autenticidad, cadena de custodia legal ni admisibilidad judicial.")
    if os.environ.get("CODESPACES") == "true":
        st.warning("Estás en GitHub Codespaces: usa únicamente datos sintéticos.")
    try:
        lab = core.Almacen(DATA_DIR)
    except core.LabError as exc:
        st.error(str(exc))
        st.stop()

    with st.sidebar:
        st.header("Investigaciones")
        with st.form("nuevo_proyecto", clear_on_submit=True):
            nombre = st.text_input("Nombre de la investigación", max_chars=100)
            descripcion = st.text_area("Descripción", max_chars=500)
            crear = st.form_submit_button("Crear investigación")
        if crear:
            try:
                st.session_state["proyecto"] = lab.crear_proyecto(nombre, descripcion)
                st.success("Investigación creada.")
            except core.LabError as exc:
                st.error(str(exc))
        proyectos = {p["project_id"]: p for p in lab.proyectos()}
        if proyectos:
            activo = st.selectbox("Proyecto activo", list(proyectos),
                                  format_func=lambda k: proyectos[k]["name"], key="proyecto")
        seccion = st.radio("Sección", ["Resumen", "Adquirir CSV", "Analizar CSV", "Bitácora", "Diagnóstico"])

    if not proyectos:
        st.info("Crea tu primera investigación en el panel izquierdo.")
        st.stop()

    try:
        if seccion == "Resumen":
            pagina_resumen(lab, proyectos[activo])
        elif seccion == "Adquirir CSV":
            pagina_importar(lab, activo)
        elif seccion == "Analizar CSV":
            pagina_analizar(lab, activo)
        elif seccion == "Bitácora":
            pagina_bitacora(lab, activo)
        else:
            pagina_diagnostico(lab)
    except core.LabError as exc:
        st.error(str(exc))


if __name__ == "__main__":
    main()
