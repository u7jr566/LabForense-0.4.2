from __future__ import annotations
import json, os, platform, shutil, sqlite3, sys, tempfile
from collections import Counter
from pathlib import Path
import streamlit as st

from app.store import Store, LabError, DuplicateArtifactError, MAX_FILE_BYTES
from app.config import resolve_data_dir
from app.planner import build_plan, load_catalog
from app.tabular import load_table, load_and_profile_verified, list_xlsx_sheets, profile_table, aggregate_decimal, pearson, pearson_significance, welch_t_test, linear_regression, compare_tables, parse_decimal, DataError
from app.simulation import monte_carlo, deterministic_scenarios, sensitivity, SimulationError
from app.documents import extract_text, compare_documents, EXTRACTABLE_EXTENSIONS
from app.duckdb_tools import run_readonly_query
from app.reports import save_report_bundle
from app.ui_extras import render_reader, render_review
from app.utils import utc_now

st.set_page_config(page_title="LabForense 0.4.2",page_icon="🔎",layout="wide")

DATA_DIR=resolve_data_dir()
try: store=Store(DATA_DIR)
except LabError as exc:
    st.error(f"No se pudo abrir la carpeta de datos «{DATA_DIR}». {exc}"); st.stop()

@st.cache_data(ttl=300,max_entries=2,show_spinner=False)
def cached_table_and_profile(path: str, expected_sha256: str, extension: str, encoding: str,
                             delimiter: str, sheet_name: str | None, decimal_sep: str,
                             thousands_sep: str, algorithm_version: str="lf04-tabular-1"):
    # algorithm_version is part of the cache key so parser changes invalidate old results.
    return load_and_profile_verified(Path(path),expected_sha256,extension,encoding,delimiter,sheet_name,decimal_sep,thousands_sep)

st.title("LabForense 0.4.2")
st.caption("Laboratorio local de investigación, análisis, simulación y trazabilidad · versión 0.4.2")
if os.environ.get("CODESPACES")=="true":
    st.warning("Estás en GitHub Codespaces. Utiliza únicamente datos sintéticos. No subas originales, bases, informes privados ni secretos.")
else:
    st.caption("Los datos se guardan localmente. La aplicación no envía archivos ni consultas a servicios externos.")

with st.sidebar:
    st.header("Investigaciones")
    with st.form("new_project",clear_on_submit=True):
        pn=st.text_input("Nombre",max_chars=120)
        po=st.text_area("Objetivo",height=70)
        pd=st.selectbox("Disciplina",["General","Legal","Estadística","Ciencia","Economía","Finanzas","Comercial","Ambiental","Salud","OSINT","DFIR","Social"])
        pj=st.text_input("Jurisdicción",value="Ecuador")
        pp=st.text_input("Periodo",placeholder="Ej. 2020–2026")
        pc=st.text_area("Descripción / alcance",height=70)
        create=st.form_submit_button("Crear investigación",use_container_width=True)
    if create:
        try:
            store.create_project(pn,po,pd,pj,pp,pc)
            st.success("Investigación creada.")
            st.rerun()
        except LabError as e: st.error(str(e))
    include_archived=st.checkbox("Mostrar investigaciones archivadas",value=False)
    projects=store.list_projects()
    active=[p for p in projects if include_archived or p["status"]=="active"]
    if active:
        labels={p["project_id"]:f"{p['name']} · {p['discipline']} · {p['status']}" for p in active}
        project_id=st.selectbox("Proyecto activo",list(labels),format_func=lambda k:labels[k])
    else:
        project_id=None
        st.info("Crea una investigación para habilitar los módulos.")
    st.divider()
    st.caption(f"Datos: `{DATA_DIR}`")

if not project_id:
    st.subheader("Comenzar")
    st.markdown("LabForense organiza investigaciones, importa tablas y documentos, produce análisis, simula escenarios y registra hipótesis, fuentes y limitaciones.")
    st.info("Crea una investigación en la barra lateral. La ayuda contiene un flujo guiado con datos sintéticos.")
    st.stop()

project=store.get_project(project_id)
tabs=st.tabs(["Resumen","Fuentes y búsqueda","Archivos y documentos","Análisis","Simulación","Hipótesis y ACH","Integridad","Informes","Ayuda"])

# A — Projects overview
with tabs[0]:
    st.subheader(project["name"])
    c1,c2,c3,c4=st.columns(4)
    overview=store.project_overview(project_id)
    c1.metric("Archivos",overview["artifacts"]); c2.metric("Fuentes",overview["sources"])
    c3.metric("Ejecuciones",overview["runs"]); c4.metric("Datos pendientes",overview["missing_data"])
    st.write("**Objetivo:**",project["objective"] or "No declarado")
    st.write("**Jurisdicción / periodo:**",project["jurisdiction"] or "No indicada", "/", project["period"] or "No indicado")
    with st.expander("Editar investigación"):
        with st.form("edit_project"):
            en=st.text_input("Nombre",value=project["name"])
            eo=st.text_area("Objetivo",value=project["objective"])
            ed=st.selectbox("Disciplina",["General","Legal","Estadística","Ciencia","Economía","Finanzas","Comercial","Ambiental","Salud","OSINT","DFIR","Social"],index=["General","Legal","Estadística","Ciencia","Economía","Finanzas","Comercial","Ambiental","Salud","OSINT","DFIR","Social"].index(project["discipline"]) if project["discipline"] in ["General","Legal","Estadística","Ciencia","Economía","Finanzas","Comercial","Ambiental","Salud","OSINT","DFIR","Social"] else 0)
            ej=st.text_input("Jurisdicción",value=project["jurisdiction"])
            ep=st.text_input("Periodo",value=project["period"])
            ec=st.text_area("Descripción",value=project["description"])
            enotes=st.text_area("Notas",value=project["notes"])
            save=st.form_submit_button("Guardar cambios")
        if save:
            store.update_project(project_id,name=en,objective=eo,discipline=ed,jurisdiction=ej,period=ep,description=ec,notes=enotes)
            st.success("Investigación actualizada."); st.rerun()
    with st.expander("Preguntas de investigación"):
        questions=st.text_area("Una pregunta por línea",value="\n".join(project["questions"]))
        if st.button("Guardar preguntas"):
            store.update_project(project_id,questions=[x.strip() for x in questions.splitlines() if x.strip()])
            st.success("Preguntas guardadas."); st.rerun()
    if project["status"]=="active":
        if st.button("Archivar esta investigación"):
            store.update_project(project_id,status="archived"); st.success("Investigación archivada."); st.rerun()
    else:
        if st.button("Reactivar esta investigación"):
            store.update_project(project_id,status="active"); st.success("Investigación reactivada."); st.rerun()
    all_sources=store.list_sources(project_id)
    if all_sources:
        st.markdown("#### Fuentes registradas")
        st.dataframe([{k:s.get(k) for k in ("title","institution","url_original","consulted_date","license")} for s in all_sources],use_container_width=True,hide_index=True)

# B — Source and search planning
with tabs[1]:
    st.subheader("Orientación de búsqueda")
    st.caption("El asistente usa un catálogo local de fuentes y reglas deterministas. No consulta Internet ni verifica la disponibilidad actual de las páginas.")
    with st.form("research_plan"):
        q=st.text_area("Pregunta o tema de investigación",placeholder="Ej. ¿Cómo evolucionó el empleo adecuado en Ecuador entre 2018 y 2025?",height=90)
        discipline=st.selectbox("Disciplina",[project["discipline"],"General","Legal","Estadística","Ciencia","Economía","Finanzas","Comercial","Ambiental","Salud","OSINT","DFIR","Social"])
        jurisdiction=st.text_input("Jurisdicción / país",value=project["jurisdiction"] or "Ecuador")
        period=st.text_input("Periodo",value=project["period"])
        entity=st.text_input("Entidad, población o sector")
        evidence_type=st.selectbox("Tipo de evidencia buscada",["datos estadísticos","normativa","informes de auditoría","artículos científicos","registros administrativos","series económicas","documentos institucionales","información geoespacial"])
        expected=st.selectbox("Formato esperado",["CSV/XLSX","PDF","CSV/PDF","JSON","HTML"])
        go=st.form_submit_button("Generar plan de búsqueda")
    if go:
        try:
            plan=build_plan(q,discipline,jurisdiction,period,entity,evidence_type,expected)
            run_id=store.record_run(project_id,"research_plan","Plan de búsqueda",{
                "question":q,"discipline":discipline,"jurisdiction":jurisdiction,"period":period,
                "entity":entity,"evidence_type":evidence_type,"expected_format":expected
            },plan,{"catalog_version":load_catalog().get("catalog_version","unknown"),"network_used":False})
            plan["run_id"]=run_id
            st.session_state["lf_plan"]=plan
        except ValueError as e: st.error(str(e))
    plan=st.session_state.get("lf_plan")
    if plan:
        st.info(plan["notice"])
        st.caption(f"Plan registrado como ejecución reproducible: `{plan.get('run_id','no registrado')}`")
        st.markdown("#### Fuentes recomendadas")
        for item in plan["recommended_sources"]:
            s=item["source"]
            with st.expander(f"{s['name']} · coincidencia {item['score']} (no es probabilidad)"):
                st.write(s["use"]); st.write("**Por qué aparece:**", "; ".join(item["why"]))
                st.write("**Limitaciones:**",s["limitations"])
                st.markdown(f"**Portal:** [{s['url']}]({s['url']})")
        st.markdown("#### Consultas sugeridas para buscadores")
        for item in plan["search_queries"]:
            st.code(item["query"]); st.caption(item["purpose"])
        st.markdown("#### Subpreguntas")
        for sub in plan["subquestions"]: st.write("- "+sub)
        st.markdown("#### Vacíos de información sugeridos")
        for gap in plan["suggested_gaps"]: st.write(f"- **{gap['question']}** {gap['why']}")
        if st.button("Guardar vacíos sugeridos en la investigación"):
            for gap in plan["suggested_gaps"]: store.add_gap(project_id,gap["question"],gap["why"])
            st.success("Vacíos añadidos."); st.rerun()
    st.divider(); st.markdown("#### Registrar fuente manualmente")
    with st.form("manual_source"):
        stext=st.text_input("Título de la fuente")
        sinst=st.text_input("Institución")
        sauthor=st.text_input("Autor")
        surl=st.text_input("URL original")
        sfinal=st.text_input("URL final, si se conoce")
        spub=st.text_input("Fecha de publicación")
        sconsult=st.text_input("Fecha de consulta",value=utc_now()[:10])
        scov=st.text_input("Cobertura temporal/geográfica")
        slic=st.text_input("Licencia / condiciones")
        sfmt=st.text_input("Formato")
        smethod=st.selectbox("Método de adquisición",["manual","ArteCrawl","API autorizada","descarga institucional","otro"])
        sdep=st.text_input("Grupo de dependencia (misma fuente original, si aplica)")
        slim=st.text_area("Limitaciones / sesgos")
        snotes=st.text_area("Notas")
        sadd=st.form_submit_button("Registrar fuente")
    if sadd:
        try: store.add_source(project_id,stext,sinst,author=sauthor,url_original=surl,url_final=sfinal,published_date=spub,consulted_date=sconsult,coverage=scov,license=slic,format=sfmt,acquisition_method=smethod,dependency_group=sdep,limitations=slim,notes=snotes)
        except LabError as e: st.error(str(e))
        else: st.success("Fuente registrada."); st.rerun()
    st.markdown("#### Datos faltantes y seguimiento")
    gaps=store.list_gaps(project_id)
    if gaps:
        st.dataframe(gaps,use_container_width=True,hide_index=True)
        gid=st.selectbox("Vacío a actualizar",[g["gap_id"] for g in gaps],format_func=lambda x:next(g["question"] for g in gaps if g["gap_id"]==x))
        gc1,gc2=st.columns(2)
        newstatus=gc1.selectbox("Estado",["pendiente","consultado","resuelto","no_disponible"])
        resultnote=gc2.text_input("Resultado / nota")
        if st.button("Actualizar vacío"): store.update_gap(gid,newstatus,resultnote); st.success("Actualizado."); st.rerun()
    else: st.caption("Todavía no hay datos faltantes registrados.")

# C — Files and documents
with tabs[2]:
    st.subheader("Ingesta de archivos y documentos")
    st.caption("Se preservan los bytes originales. Las extracciones y transformaciones son derivados; no reemplazan el original.")
    upload=st.file_uploader("Incorporar archivo",type=["csv","xlsx","json","parquet","pdf","txt","srt","vtt","docx"],help="Límite inicial: 20 MB por archivo.")
    if upload:
        meta_title=st.text_input("Fuente/título asociado (opcional)",key="upload_title")
        source_choices=store.list_sources(project_id)
        selected_source=st.selectbox("Vincular a fuente registrada (opcional)",["(sin fuente)"]+[x["source_id"] for x in source_choices],
            format_func=lambda x:"(sin fuente)" if x=="(sin fuente)" else next(y["title"] for y in source_choices if y["source_id"]==x),key="upload_source")
        if st.button("Preservar original y calcular SHA-256"):
            try:
                a=store.ingest_bytes(project_id,upload.name,upload.getvalue(),{"media_type":upload.type,"source_title":meta_title,
                    "source_id":None if selected_source=="(sin fuente)" else selected_source})
                st.success(f"Original preservado. SHA-256: {a['sha256']}")
            except (LabError,DuplicateArtifactError) as e: st.error(str(e))
    artifacts=store.list_artifacts(project_id)
    if artifacts:
        st.markdown("#### Archivos incorporados")
        st.dataframe([{ "nombre":a["original_name"],"tipo":a["extension"],"bytes":a["size_bytes"],"SHA-256":a["sha256"],"adquirido UTC":a["ingested_at_utc"]} for a in artifacts],use_container_width=True,hide_index=True)
        aid=st.selectbox("Documento para examinar",[a["artifact_id"] for a in artifacts],format_func=lambda x:next(a["original_name"] for a in artifacts if a["artifact_id"]==x))
        selected=store.get_artifact(aid)
        if selected["extension"] in EXTRACTABLE_EXTENSIONS:
            if st.button("Extraer texto / actualizar extracción"):
                try:
                    d=extract_text(store,aid)
                    if d["status"]=="requiere_ocr": st.warning("PDF sin texto seleccionable. Marcado como requiere OCR; no se descargó ni ejecutó OCR.")
                    else: st.success(f"Texto extraído: {d['characters']:,} caracteres; páginas: {d['pages']}.")
                    for note in d["warnings"]: st.warning(note)
                except Exception as e: st.error(str(e))
            query=st.text_input("Buscar frase en textos extraídos de toda la investigación",key="doc_search")
            if st.button("Buscar en documentos"):
                hits=store.search_document_text(project_id,query)
                if not hits: st.info("No se encontraron coincidencias en los textos extraídos e íntegros.")
                for h in hits: st.write(f"**{h['filename']}** · página {h['page'] or 'no aplica'}"); st.code(h["excerpt"])
            render_reader(store,project_id,aid)
        st.markdown("#### Comparar documentos")
        docs=[a for a in artifacts if a["extension"] in EXTRACTABLE_EXTENSIONS]
        if len(docs)>=2:
            ca=st.selectbox("Documento A",[a["artifact_id"] for a in docs],format_func=lambda x:next(a["original_name"] for a in docs if a["artifact_id"]==x),key="cmp_a")
            cb=st.selectbox("Documento B",[a["artifact_id"] for a in docs],format_func=lambda x:next(a["original_name"] for a in docs if a["artifact_id"]==x),key="cmp_b")
            if st.button("Comparar texto extraído"):
                try: st.json(compare_documents(store,ca,cb))
                except Exception as e: st.error(str(e))
    else: st.info("Aún no se han incorporado archivos.")

# D — Data analysis
with tabs[3]:
    st.subheader("Análisis de datos")
    tabular=[a for a in store.list_artifacts(project_id) if a["extension"] in (".csv",".xlsx",".json",".parquet")]
    if not tabular: st.info("Incorpora CSV, XLSX, JSON o Parquet para habilitar el análisis.")
    else:
        aid=st.selectbox("Conjunto de datos",[a["artifact_id"] for a in tabular],format_func=lambda x:next(a["original_name"] for a in tabular if a["artifact_id"]==x),key="analysis_file")
        encoding=st.selectbox("Codificación (CSV)",["utf-8-sig","cp1252","utf-16"])
        delim=st.selectbox("Delimitador (CSV)", [",",";","TAB","|"],format_func=lambda x:"Tabulador" if x=="TAB" else x)
        decimal_sep=st.selectbox("Separador decimal para perfil/operaciones",[".",","])
        thousands=st.selectbox("Separador de miles (no inferido)",["(ninguno)",",",".","espacio","apóstrofo"])
        ts={"(ninguno)":"",",":",",".":".","espacio":" ","apóstrofo":"'"}[thousands]
        try:
            a=store.get_artifact(aid); path=store.resolve_artifact(a)
            ver=store.verify_artifact(aid)
            if ver["status"]!="CORRECTO": st.error("Integridad no válida. Análisis bloqueado.")
            else:
                sheet_name=None
                if a["extension"]==".xlsx":
                    sheet_names=list_xlsx_sheets(path)
                    sheet_name=st.selectbox("Hoja del libro",sheet_names,key="analysis_sheet")
                table,prof=cached_table_and_profile(str(path),a["sha256"],a["extension"],encoding,
                    "\t" if delim=="TAB" else delim,sheet_name,decimal_sep,ts)
                st.success(f"SHA-256 coincide con el registrado al incorporar el archivo · {len(table.rows):,} filas · {len(table.columns)} columnas")
                st.caption("Lectura y perfil en caché temporal por SHA-256 + parámetros (máximo 2 conjuntos, 5 minutos); la integridad se verifica en cada interacción.")
                st.dataframe([dict(zip(table.columns,r)) for r in table.rows[:25]],use_container_width=True,hide_index=True)
                st.markdown("#### Perfil de calidad")
                st.write({k:prof[k] for k in ("rows","columns","duplicate_rows","source_format","sheet")})
                st.dataframe(prof["column_profiles"],use_container_width=True,hide_index=True)
                if table.warnings:
                    for warning in table.warnings: st.warning(warning)
                if st.button("Guardar perfil reproducible"):
                    rid=store.record_run(project_id,"profile","Perfil de calidad",{"artifact_id":aid,"sha256":a["sha256"],"encoding":encoding,"delimiter":"\t" if delim=="TAB" else delim,"sheet":sheet_name,"decimal_sep":decimal_sep,"thousands_sep":ts},prof,{"input_sha256":a["sha256"]})
                    st.success(f"Perfil guardado. run_id={rid}")
                st.markdown("#### Agregación decimal exacta")
                if len(table.columns)>=2:
                    left,right=st.columns(2)
                    gcol=left.selectbox("Agrupar por",table.columns,key="agg_g")
                    vcol=right.selectbox("Sumar",[c for c in table.columns if c!=gcol],key="agg_v")
                    currency=st.checkbox("Permitir símbolos monetarios comunes")
                    percent=st.checkbox("Interpretar % como proporción (dividir entre 100)")
                    scientific=st.checkbox("Permitir notación científica (ej. 1e5)")
                    if st.button("Calcular suma agrupada"):
                        try:
                            result=aggregate_decimal(table,gcol,vcol,decimal_sep,ts,currency,percent,scientific)
                            rid=store.record_run(project_id,"aggregation","Agregación decimal",{"artifact_id":aid,"sha256":a["sha256"],"encoding":encoding,"delimiter":"\t" if delim=="TAB" else delim,"sheet":sheet_name,"group":gcol,"value":vcol,"decimal_sep":decimal_sep,"thousands_sep":ts,"currency":currency,"percent":percent,"scientific":scientific},result,{"input_sha256":a["sha256"]})
                            st.dataframe(result["groups"],use_container_width=True,hide_index=True); st.write(result["counts"]); st.caption(result["warning"])
                            st.success(f"Ejecución registrada: {rid}")
                        except DataError as e: st.error(str(e))
                st.markdown("#### Consulta SQL de solo lectura (DuckDB)")
                sql=st.text_area("Consulta sobre la tabla en memoria `dataset`",value="SELECT * FROM dataset LIMIT 20",height=90)
                if st.button("Ejecutar consulta SQL"):
                    try:
                        qres=run_readonly_query(table,sql)
                        st.dataframe([dict(zip(qres["columns"],r)) for r in qres["rows"]],use_container_width=True,hide_index=True)
                        st.caption(f"DuckDB {qres['engine']} · {qres['row_count']} filas mostradas. {qres['warning']}")
                        rid=store.record_run(project_id,"duckdb_query","Consulta SQL de solo lectura",{"artifact_id":aid,"input_sha256":a["sha256"],"sql":sql},qres,{"input_sha256":a["sha256"]})
                        st.success(f"Consulta registrada: {rid}")
                    except DataError as e: st.error(str(e))
                st.markdown("#### Correlación y regresión lineal")
                if len(table.columns)>=2:
                    n1,n2=st.columns(2)
                    xcol=n1.selectbox("Variable X",table.columns,key="corr_x")
                    ycol=n2.selectbox("Variable Y",[c for c in table.columns if c!=xcol],key="corr_y")
                    if st.button("Calcular Pearson y regresión"):
                        xs=[]; ys=[]; invalid_pairs=0; missing_pairs=0
                        for row in table.rows:
                            try:
                                x=parse_decimal(row[table.columns.index(xcol)],decimal_sep,ts,currency,percent,scientific)
                                y=parse_decimal(row[table.columns.index(ycol)],decimal_sep,ts,currency,percent,scientific)
                                if x is not None and y is not None: xs.append(float(x)); ys.append(float(y))
                                else: missing_pairs+=1
                            except DataError: invalid_pairs+=1
                        try:
                            significance=pearson_significance(xs,ys) if len(xs)>=3 else {"p_value_two_tailed":None,"warning":"Se requieren al menos tres pares para el p-valor."}
                            result={"correlation_pearson":pearson(xs,ys),"pearson_significance":significance,
                                    "regression_y_on_x":linear_regression(xs,ys),"n_pairs":len(xs),"missing_pairs":missing_pairs,"invalid_pairs":invalid_pairs,
                                    "warning":"La correlación no implica causalidad. Revise selección, valores extremos, independencia, linealidad y observaciones influyentes."}
                            rid=store.record_run(project_id,"statistics","Correlación y regresión",{"artifact_id":aid,"sha256":a["sha256"],"encoding":encoding,"delimiter":"\t" if delim=="TAB" else delim,"sheet":sheet_name,"x":xcol,"y":ycol,"decimal_sep":decimal_sep,"thousands_sep":ts,"currency":currency,"percent":percent,"scientific":scientific},result,{"input_sha256":a["sha256"]})
                            st.json(result); st.success(f"Ejecución registrada: {rid}")
                        except DataError as e: st.error(str(e))
                    st.markdown("#### Prueba de Welch: comparación de medias entre dos grupos")
                    group_col=st.selectbox("Columna de grupos",[c for c in table.columns if c!=ycol],key="welch_group_col")
                    value_col=st.selectbox("Variable numérica",[c for c in table.columns if c!=group_col],key="welch_value_col")
                    group_index=table.columns.index(group_col)
                    common_groups=[value for value,count in Counter(r[group_index] for r in table.rows if r[group_index].strip()).most_common(20)]
                    if len(common_groups)>=2:
                        default_a=common_groups[0]; default_b=common_groups[1]
                        st.caption("Valores sugeridos: " + ", ".join(repr(x) for x in common_groups[:10]) + ". Puedes introducir otros valores exactos.")
                        ga=st.text_input("Valor exacto del grupo A",value=default_a,key="welch_a")
                        gb=st.text_input("Valor exacto del grupo B",value=default_b,key="welch_b")
                        if st.button("Comparar medias (Welch)"):
                            if ga==gb: st.error("Los valores de grupo A y B deben ser distintos.")
                            else:
                                va=[]; vb=[]; missing=0; invalid=0
                                for row in table.rows:
                                    label=row[table.columns.index(group_col)]
                                    if label not in (ga,gb): continue
                                    try:
                                        number=parse_decimal(row[table.columns.index(value_col)],decimal_sep,ts,currency,percent,scientific)
                                        if number is None: missing+=1
                                        elif label==ga: va.append(float(number))
                                        else: vb.append(float(number))
                                    except DataError: invalid+=1
                                try:
                                    test=welch_t_test(va,vb); test.update({"group_column":group_col,"value_column":value_col,"group_a":ga,"group_b":gb,"missing_values":missing,"invalid_values":invalid})
                                    run=store.record_run(project_id,"welch_t_test","Prueba de Welch",{"artifact_id":aid,"sha256":a["sha256"],"group_column":group_col,"value_column":value_col,"group_a":ga,"group_b":gb,"decimal_sep":decimal_sep,"thousands_sep":ts,"currency":currency,"percent":percent,"scientific":scientific},test,{"input_sha256":a["sha256"]})
                                    st.json(test); st.success(f"Prueba registrada: {run}")
                                except DataError as e: st.error(str(e))
                    else:
                        st.info("La columna seleccionada no contiene dos grupos con valores.")
        except Exception as e: st.error(f"No se pudo analizar el archivo: {type(e).__name__}: {e}")
        st.markdown("#### Comparación entre dos conjuntos mediante clave")
        if len(tabular)>=2:
            left_id=st.selectbox("Archivo anterior",[a["artifact_id"] for a in tabular],format_func=lambda x:next(a["original_name"] for a in tabular if a["artifact_id"]==x),key="compare_left")
            right_id=st.selectbox("Archivo nuevo",[a["artifact_id"] for a in tabular],format_func=lambda x:next(a["original_name"] for a in tabular if a["artifact_id"]==x),key="compare_right")
            key=st.text_input("Nombre de la clave común")
            if st.button("Comparar por clave"):
                try:
                    la=store.get_artifact(left_id); ra=store.get_artifact(right_id)
                    if store.verify_artifact(left_id)["status"]!="CORRECTO" or store.verify_artifact(right_id)["status"]!="CORRECTO": raise DataError("Uno de los originales no superó el hash.")
                    lt=load_table(store.resolve_artifact(la),la["extension"],encoding,"\t" if delim=="TAB" else delim)
                    rt=load_table(store.resolve_artifact(ra),ra["extension"],encoding,"\t" if delim=="TAB" else delim)
                    result=compare_tables(lt,rt,key); rid=store.record_run(project_id,"dataset_comparison","Comparación de conjuntos",{"left_sha256":la["sha256"],"right_sha256":ra["sha256"],"key":key},result)
                    st.json(result); st.success(f"Comparación registrada: {rid}")
                except Exception as e: st.error(str(e))

# E — Scenario / sensitivity / Monte Carlo
with tabs[4]:
    st.subheader("Simulación y escenarios")
    st.warning("Las simulaciones son resultados condicionados a supuestos y distribuciones. No son hechos observados ni predicciones garantizadas.")
    formula=st.text_input("Fórmula matemática",value="cost * quantity",help="Variables, + - * / ** %, paréntesis y funciones abs/min/max/sqrt/log/exp/round. No admite Python ni eval.")
    scenarios_default={"base":{"cost":100,"quantity":100},"optimista":{"cost":90,"quantity":115},"pesimista":{"cost":115,"quantity":85}}
    scen_text=st.text_area("Escenarios deterministas (JSON)",value=json.dumps(scenarios_default,ensure_ascii=False,indent=2),height=160)
    if st.button("Calcular escenarios"):
        try:
            scenarios=json.loads(scen_text); result=deterministic_scenarios(formula,scenarios)
            rid=store.record_run(project_id,"scenarios","Escenarios deterministas",{"formula":formula,"scenarios":scenarios},result)
            st.json(result); st.success(f"Escenarios guardados: {rid}")
        except Exception as e: st.error(str(e))
    st.markdown("#### Sensibilidad univariada")
    base_default={"cost":100,"quantity":100}; ranges_default={"cost":{"low":80,"high":120},"quantity":{"low":80,"high":120}}
    base_text=st.text_area("Valores base",value=json.dumps(base_default),key="sens_base")
    ranges_text=st.text_area("Rangos por variable",value=json.dumps(ranges_default),key="sens_ranges")
    steps=st.slider("Puntos por variable",3,31,11)
    if st.button("Ejecutar sensibilidad"):
        try:
            res=sensitivity(formula,json.loads(base_text),json.loads(ranges_text),steps)
            rid=store.record_run(project_id,"sensitivity","Análisis de sensibilidad",{"formula":formula,"base":json.loads(base_text),"ranges":json.loads(ranges_text),"steps":steps},res)
            st.json(res)
            chart=[{"variable":name,"impact_range":res["sensitivity"][name]["impact_range"]} for name in res["ranking"]]
            if chart: st.bar_chart(chart,x="variable",y="impact_range")
            st.success(f"Sensibilidad registrada: {rid}")
        except Exception as e: st.error(str(e))
    st.markdown("#### Simulación Monte Carlo")
    vars_default={"cost":{"distribution":"uniform","low":90,"high":110},"quantity":{"distribution":"triangular","low":80,"mode":100,"high":130}}
    variables_text=st.text_area("Variables y distribuciones (JSON)",value=json.dumps(vars_default,ensure_ascii=False,indent=2),height=170)
    mc1,mc2,mc3=st.columns(3)
    iterations=mc1.number_input("Iteraciones",min_value=100,max_value=100000,value=10000,step=100)
    seed=mc2.number_input("Semilla",min_value=0,max_value=2147483647,value=42,step=1)
    threshold=mc3.number_input("Umbral (opcional; se usa si se marca)",value=10000.0)
    use_threshold=st.checkbox("Calcular probabilidad de superar el umbral")
    if st.button("Ejecutar Monte Carlo"):
        try:
            variables=json.loads(variables_text); res=monte_carlo(formula,variables,int(iterations),int(seed),threshold if use_threshold else None)
            rid=store.record_run(project_id,"monte_carlo","Simulación Monte Carlo",{"formula":formula,"variables":variables,"iterations":int(iterations),"seed":int(seed),"threshold":threshold if use_threshold else None},res)
            st.json(res["summary"]); st.write("Resumen de entradas:"); st.json(res["variable_summary"])
            hist=[{"intervalo":f"{b['lower']:.4g} – {b['upper']:.4g}","frecuencia":b["count"]} for b in res["histogram"]]
            if hist: st.bar_chart(hist,x="intervalo",y="frecuencia")
            if res["summary"].get("probability_above_threshold") is not None:
                st.metric("Probabilidad simulada de superar el umbral",f"{100*res['summary']['probability_above_threshold']:.2f}%")
            st.caption(res["interpretation"]); st.success(f"Monte Carlo registrado: {rid}")
        except Exception as e: st.error(str(e))

# F — claims and ACH
with tabs[5]:
    st.subheader("Afirmaciones, hipótesis y evidencia (ACH)")
    with st.form("new_claim"):
        claim=st.text_area("Afirmación concreta")
        scope=st.text_input("Alcance / contexto")
        status=st.selectbox("Clasificación",["A","B","C","D","E","F"],format_func=lambda x:{"A":"A — Hecho verificado","B":"B — Corroborado","C":"C — Atribuido","D":"D — Inferencia","E":"E — No verificado / inconcluso","F":"F — Contradicho"}[x])
        conf=st.selectbox("Confianza declarada",["ALTA","MEDIA","BAJA","INSUFICIENTE"])
        just=st.text_area("Justificación de la clasificación y confianza")
        addc=st.form_submit_button("Registrar afirmación")
    if addc:
        try: store.add_claim(project_id,claim,scope,status,conf,just); st.success("Afirmación registrada."); st.rerun()
        except LabError as e: st.error(str(e))
    with st.form("new_hypothesis"):
        hl=st.text_input("Etiqueta de hipótesis rival"); hd=st.text_area("Descripción")
        addh=st.form_submit_button("Registrar hipótesis")
    if addh:
        try: store.add_hypothesis(project_id,hl,hd); st.success("Hipótesis registrada."); st.rerun()
        except Exception as e: st.error(str(e))
    claims=store.list_claims(project_id); hypotheses=store.list_hypotheses(project_id)
    st.markdown("#### Afirmaciones registradas")
    if claims: st.dataframe(claims,use_container_width=True,hide_index=True)
    else: st.caption("Todavía no hay afirmaciones.")
    st.markdown("#### Hipótesis")
    if hypotheses: st.dataframe(hypotheses,use_container_width=True,hide_index=True)
    else: st.caption("Todavía no hay hipótesis.")
    if claims:
        sources_for_project=store.list_sources(project_id)
        artifacts_for_project=store.list_artifacts(project_id)
        with st.form("claim_evidence_form"):
            ecid=st.selectbox("Afirmación a vincular",[c["claim_id"] for c in claims],format_func=lambda x:next(c["statement"] for c in claims if c["claim_id"]==x))
            esource=st.selectbox("Fuente asociada",["(sin fuente)" ]+[x["source_id"] for x in sources_for_project],format_func=lambda x:"(sin fuente)" if x=="(sin fuente)" else next(y["title"] for y in sources_for_project if y["source_id"]==x))
            eartifact=st.selectbox("Archivo asociado",["(sin archivo)"]+[x["artifact_id"] for x in artifacts_for_project],format_func=lambda x:"(sin archivo)" if x=="(sin archivo)" else next(y["original_name"] for y in artifacts_for_project if y["artifact_id"]==x))
            locator=st.text_input("Localizador (página, sección, línea o fragmento)")
            relation=st.selectbox("Relación",["apoya","contradice","contexto","procedencia","no_discriminante"])
            enote=st.text_area("Nota")
            link_ev=st.form_submit_button("Vincular evidencia")
        if link_ev:
            try:
                store.add_claim_evidence(ecid,None if esource=="(sin fuente)" else esource,None if eartifact=="(sin archivo)" else eartifact,locator,relation,enote)
                st.success("Evidencia vinculada."); st.rerun()
            except Exception as e: st.error(str(e))
    if claims and hypotheses:
        with st.form("ach_row"):
            cid=st.selectbox("Afirmación",[c["claim_id"] for c in claims],format_func=lambda x:next(c["statement"] for c in claims if c["claim_id"]==x))
            hid=st.selectbox("Hipótesis",[h["hypothesis_id"] for h in hypotheses],format_func=lambda x:next(h["label"] for h in hypotheses if h["hypothesis_id"]==x))
            ev=st.text_input("Evidencia / identificador o cita")
            assessment=st.selectbox("Relación",["consistente","inconsistente","no_discriminante","no_disponible"])
            explanation=st.text_area("Explicación")
            changes=st.text_area("¿Qué evidencia podría cambiar la evaluación?")
            ach=st.form_submit_button("Añadir fila ACH")
        if ach:
            try: store.add_ach_row(cid,hid,ev,assessment,explanation,changes); st.success("Fila ACH añadida."); st.rerun()
            except Exception as e: st.error(str(e))
    evidence_rows=store.list_claim_evidence(project_id)
    ach_rows=store.list_ach_rows(project_id)
    if evidence_rows:
        st.markdown("#### Evidencia vinculada")
        st.dataframe(evidence_rows,use_container_width=True,hide_index=True)
    if ach_rows:
        st.markdown("#### Matriz ACH")
        st.dataframe(ach_rows,use_container_width=True,hide_index=True)
    render_review(store,project_id)

# G — integrity
with tabs[6]:
    st.subheader("Integridad y trazabilidad")
    result=store.verify_all_artifacts(project_id)
    if result:
        shown_status={"CORRECTO":"HASH COINCIDENTE","MODIFICADO":"HASH DISTINTO"}
        st.dataframe([{**row,"status":shown_status.get(row["status"],row["status"])} for row in result],use_container_width=True,hide_index=True)
        st.caption("HASH COINCIDENTE: el SHA-256 calculado ahora es igual al registrado al incorporar el archivo; los bytes no han cambiado desde entonces. "
                   "No acredita autenticidad, autoría, veracidad ni validez jurídica. El registro está en la misma carpeta de datos: guarda el ancla fuera de ella.")
    else: st.info("No hay originales registrados.")
    if st.button("Verificar bitácora local"):
        st.json(store.verify_log())
    anchor=store.export_anchor()
    st.download_button("Descargar ancla de bitácora (guardar fuera del equipo)",anchor,file_name="labforense_anchor.json",mime="application/json")
    st.caption("Sin ancla: la cadena puede ser internamente coherente, pero no permite detectar el borrado de los últimos eventos. Guarde la ancla fuera del directorio de datos.")
    if st.button("Preparar respaldo ZIP verificado"):
        try:
            temp_dir=tempfile.TemporaryDirectory(prefix="lf04-download-")
            backup_path=Path(temp_dir.name)/f"labforense_backup_{project_id[:8]}.zip"
            backup_info=store.backup_zip_to(backup_path)
            st.session_state["backup_download"]={"path":str(backup_path),"temp_dir":temp_dir,"info":backup_info}
        except Exception as e: st.error(f"No se pudo crear el respaldo: {e}")
    backup_download=st.session_state.get("backup_download")
    if backup_download and Path(backup_download["path"]).is_file():
        with open(backup_download["path"],"rb") as backup_handle:
            st.download_button("Descargar respaldo ZIP con SHA256SUMS",backup_handle,file_name=f"labforense_backup_{project_id[:8]}.zip",mime="application/zip")
        st.caption(f"Respaldo temporal: {backup_download['info']['files']} archivos · {backup_download['info']['bytes']:,} bytes.")
    st.caption("El respaldo no está cifrado. Guárdelo en un medio protegido; no lo suba a GitHub/Codespaces si contiene datos reales.")

# H — Reports
with tabs[7]:
    st.subheader("Informes reproducibles")
    st.caption("Una sola generación produce JSON, Markdown, CSV, HTML y PDF con el mismo identificador de informe.")
    if st.button("Generar paquete de informes"):
        try:
            rid,payloads,report=save_report_bundle(store,project_id)
            st.session_state["last_report_bundle"]={"run_id":rid,"payloads":payloads}
            st.success(f"Paquete generado. run_id={rid} · {len(payloads)} formatos registrados.")
        except Exception as e: st.error(str(e))
    bundle=st.session_state.get("last_report_bundle")
    if bundle:
        mime={"md":"text/markdown","json":"application/json","csv":"text/csv","html":"text/html","pdf":"application/pdf"}
        names={"md":"Markdown","json":"JSON","csv":"CSV","html":"HTML","pdf":"PDF"}
        st.write(f"Identificador común: `{bundle['run_id']}`")
        cols=st.columns(5)
        for idx,(ext,payload) in enumerate(bundle["payloads"].items()):
            cols[idx].download_button(names[ext],payload,file_name=f"informe_{bundle['run_id']}.{ext}",mime=mime[ext],key=f"download_report_{ext}")
    runs=store.list_runs(project_id)
    if runs: st.markdown("#### Historial de ejecuciones"); st.dataframe([{k:r[k] for k in ("run_id","kind","title","created_at_utc")} for r in runs],use_container_width=True,hide_index=True)

# I — Help and diagnostics
with tabs[8]:
    st.subheader("Ayuda y diagnóstico")
    st.markdown("""
### Flujo recomendado
1. Crea una investigación y define objetivo, jurisdicción y periodo.
2. Utiliza **Fuentes y búsqueda** para obtener un plan de búsqueda; revisa cada sugerencia y sus limitaciones.
3. Adquiere o descarga la fuente con tu procedimiento autorizado (por ejemplo, ArteCrawl independiente) y registra sus metadatos.
4. Incorpora el archivo; comprueba el SHA-256 y conserva el original. Para PDF, DOCX, TXT, SRT, VTT o JSON, extrae el texto y léelo en **Archivos y documentos** (líneas numeradas, búsqueda, descarga y citas con localizador); revisa los avisos de lo que no se extrae.
5. Para CSV/XLSX/JSON/Parquet realiza un perfil y el análisis pertinente. Elige expresamente los separadores numéricos.
6. Define hipótesis alternativas, vincula evidencia y registra qué información falta. La revisión de huecos señala lo que falta registrar; no decide qué vale como prueba.
7. Ejecuta escenarios deterministas, sensibilidad o Monte Carlo con supuestos explícitos y semilla.
8. Genera el informe y conserva el manifiesto y hashes.

### Interpretación
- Un hash detecta cambios respecto del valor de referencia; no demuestra autenticidad, autoría ni verdad.
- Una correlación no demuestra causalidad.
- Un p-valor no es la probabilidad de que una hipótesis sea verdadera.
- Una simulación muestra resultados condicionados por supuestos; no es una predicción.
- El catálogo de fuentes es local y no consulta Internet automáticamente.
- PDF escaneado se marca como OCR pendiente; esta versión no incorpora motor OCR.
- La extracción de DOCX no recupera notas al pie, encabezados, comentarios, cuadros de texto ni cambios controlados, y no incluye la numeración automática de Word; compara con el original antes de citar.
""")
    st.markdown("#### Diagnóstico")
    try:
        import duckdb, streamlit as streamlit_pkg, pyarrow
        versions={"LabForense":"0.4.2","Python":platform.python_version(),"Streamlit":streamlit_pkg.__version__,"DuckDB":duckdb.__version__,"PyArrow":pyarrow.__version__,"SQLite":sqlite3.sqlite_version,"disco_libre_GB":round(shutil.disk_usage(DATA_DIR).free/1024**3,2),"directorio_datos":str(DATA_DIR)}
        st.json(versions)
    except Exception as e: st.warning(f"Diagnóstico parcial: {e}")
    if st.button("Comprobar escritura temporal"):
        try:
            with tempfile.TemporaryDirectory(dir=DATA_DIR) as td:
                p=Path(td)/"test.txt"; p.write_text("LabForense 0.4",encoding="utf-8"); ok=p.read_text(encoding="utf-8")=="LabForense 0.4"
            st.success("Prueba de escritura temporal correcta." if ok else "La prueba no coincidió.")
        except Exception as e: st.error(str(e))
    st.caption(f"Almacén activo: {DATA_DIR}")

st.divider()
st.caption("LabForense 0.4 · Local-first · Datos originales preservados · No certifica autenticidad ni admisibilidad judicial")
