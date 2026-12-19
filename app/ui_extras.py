"""Piezas de interfaz añadidas en 0.4.2: lector del texto extraído y revisión de afirmaciones/huecos.

Cada función se llama desde ``app/main.py``. Toda la lógica que decide qué mostrar vive en ``reader.py``, ``review.py``
y ``documents.py``, que no importan Streamlit y tienen pruebas propias.
"""
from __future__ import annotations
from pathlib import Path
import streamlit as st
from app import reader
from app.documents import extraction_warnings, has_extracted_text, read_extracted_text
from app.review import claim_matrix, review_gaps
from app.store import LabError

SIZES = [40, 80, 150, 300]
RELATIONS = ["apoya", "contradice", "contexto", "procedencia", "no_discriminante"]


def _move(key: str, delta: int, maximum: int) -> None:
    st.session_state[key] = min(max(1, int(st.session_state.get(key, 1)) + delta), max(1, maximum))


def _set_range(start_key: str, end_key: str, first: int, last: int) -> None:
    st.session_state[start_key] = first
    st.session_state[end_key] = last


def _clamp(key: str, maximum: int, default: int = 1) -> None:
    """Deja el valor guardado dentro del texto actual (el texto puede haberse vuelto a extraer y ser más corto)."""
    st.session_state[key] = min(max(1, int(st.session_state.get(key, default))), maximum)


def render_reader(store, project_id: str, artifact_id: str) -> None:
    st.markdown("#### Lector del texto extraído")
    if not has_extracted_text(store, artifact_id):
        st.caption("Todavía no hay texto extraído de este documento. Pulsa «Extraer texto / actualizar extracción».")
        return
    try:
        info = read_extracted_text(store, artifact_id)
    except LabError as exc:
        st.error(str(exc))
        return
    artifact = info["artifact"]
    lines = reader.split_lines(info["text"])
    total = len(lines)
    pages = f" · {info['pages']} páginas" if info["pages"] else ""
    st.caption(f"Original SHA-256 `{artifact['sha256']}` · texto derivado SHA-256 `{info['sha256']}` (comprobado al abrir) · "
               f"extraído {info['extracted_at_utc']} · {total:,} líneas · {len(info['text']):,} caracteres{pages}")
    if info["status"] == "requiere_ocr":
        st.warning("PDF sin texto seleccionable: no hay texto que leer. Esta versión no hace OCR.")
    for note in extraction_warnings(store, artifact_id):
        st.warning(note)
    st.caption("Los avisos son una revisión automática del paquete DOCX; que no haya avisos no garantiza que la extracción sea completa. "
               "Compara con el original antes de citar. Las líneas se cuentan como `sed -n 'Np'`.")
    st.download_button("Descargar texto derivado (TXT, bytes idénticos a los registrados)", info["data"],
                       file_name=f"{Path(artifact['original_name']).stem}.derivado.txt", mime="text/plain", key=f"rd_dl_{artifact_id}")
    if total == 0:
        st.info("El texto derivado está vacío.")
        return

    start_key = f"rd_start_{artifact_id}"
    _clamp(start_key, total)
    left, middle, right = st.columns([3, 1, 1])
    query = left.text_input("Buscar en este texto (sin distinguir mayúsculas; sí distingue tildes; no cruza saltos de línea)", key=f"rd_q_{artifact_id}")
    size = middle.selectbox("Líneas por vista", SIZES, index=1, key=f"rd_size_{artifact_id}")
    start = right.number_input("Ir a la línea", min_value=1, max_value=total, step=1, key=start_key)
    jump = 0
    if query.strip():
        try:
            result = reader.search_lines(lines, query)
        except ValueError as exc:
            st.error(str(exc))
            result = None
        if result is not None:
            if not result["hits"]:
                hint = reader.accent_hint(lines, query)
                if hint:
                    st.warning(f"Sin coincidencias exactas. Ignorando las tildes (la ñ cuenta como n) habría {hint['total_occurrences']} coincidencia(s) "
                               f"en {hint['lines_with_matches']} línea(s). Esta búsqueda distingue tildes: escribe la palabra como aparece en el texto.")
                else:
                    st.info("Sin coincidencias en este texto.")
            else:
                page_by_line = reader.page_index(lines)
                st.caption(f"{result['total_occurrences']} coincidencia(s) en {result['lines_with_matches']} línea(s)"
                           + (f"; se muestran las primeras {len(result['hits'])}." if result["truncated"] else "."))
                st.dataframe([{"línea": h["line"], "página": page_by_line[h["line"] - 1], "texto": h["text"]} for h in result["hits"]],
                             hide_index=True, width="stretch")
                options = [0] + [h["line"] for h in result["hits"]]
                jump = st.selectbox("Ver una coincidencia en contexto", options, key=f"rd_jump_{artifact_id}",
                                    format_func=lambda n: "(usar «Ir a la línea»)" if n == 0 else f"línea {n}")
    first = max(1, jump - 3) if jump else int(start)
    body, a, b = reader.numbered_view(lines, first, int(size))
    nav_left, nav_right, nav_text = st.columns([1, 1, 6])
    nav_left.button("◀ Anterior", key=f"rd_prev_{artifact_id}", on_click=_move, args=(start_key, -int(size), total))
    nav_right.button("Siguiente ▶", key=f"rd_next_{artifact_id}", on_click=_move, args=(start_key, int(size), total))
    nav_text.caption(f"Mostrando líneas {a}–{b} de {total:,}.")
    st.code(body, language=None, wrap_lines=True)

    st.markdown("##### Citar un fragmento")
    cs_key, ce_key = f"rd_cs_{artifact_id}", f"rd_ce_{artifact_id}"
    _clamp(cs_key, total, a)
    _clamp(ce_key, total, a)
    cite_a, cite_b, cite_c = st.columns([1, 1, 2])
    cs = int(cite_a.number_input("Desde la línea", min_value=1, max_value=total, step=1, key=cs_key))
    ce = int(cite_b.number_input("Hasta la línea", min_value=1, max_value=total, step=1, key=ce_key))
    cite_c.button(f"Usar las líneas visibles ({a}–{b})", key=f"rd_use_{artifact_id}", on_click=_set_range, args=(cs_key, ce_key, a, b))
    if ce < cs:
        st.warning("«Hasta la línea» debe ser mayor o igual que «Desde la línea».")
        return
    st.code(reader.citation_text(artifact["original_name"], artifact["sha256"], info["sha256"], lines, cs, ce), language=None, wrap_lines=True)
    claims = store.list_claims(project_id)
    if not claims:
        st.caption("Para vincular el fragmento como evidencia, registra primero una afirmación en «Hipótesis y ACH».")
        return
    with st.form(f"rd_evidence_{artifact_id}"):
        claim_id = st.selectbox("Afirmación", [c["claim_id"] for c in claims],
                                format_func=lambda x: next(c["statement"] for c in claims if c["claim_id"] == x)[:140])
        relation = st.selectbox("Relación", RELATIONS)
        keep_quote = st.checkbox("Guardar la cita literal en la nota", value=True)
        submitted = st.form_submit_button("Vincular este fragmento como evidencia")
    if submitted:
        try:
            where = reader.locator(lines, cs, ce, info["sha256"])
            text, omitted = reader.quote(lines, cs, ce, limit=1500)
            note = f"Cita literal: «{text}»" if keep_quote and not omitted else "Cita literal no copiada (supera 1500 caracteres o se pidió omitirla); ver localizador."
            store.add_claim_evidence(claim_id, artifact.get("source_id"), artifact_id, where, relation, note)
            st.success(f"Evidencia vinculada: {where}")
        except (LabError, ValueError) as exc:
            st.error(str(exc))


def render_review(store, project_id: str) -> None:
    st.markdown("#### Matriz de afirmaciones y evidencia")
    st.caption("Muestra lo que está registrado: evidencia que apoya, evidencia que contradice y su localizador. No decide cuál pesa más.")
    rows = claim_matrix(store, project_id)
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("Todavía no hay afirmaciones registradas.")
    st.markdown("#### Revisión de huecos (orientación; tú decides qué vale como prueba)")
    items = review_gaps(store, project_id)
    if not items:
        st.success("No hay avisos con lo registrado hasta ahora. Esto no significa que el análisis esté completo.")
        return
    to_review = sum(1 for item in items if item["nivel"] == "revisar")
    st.caption(f"{to_review} punto(s) para revisar · {len(items) - to_review} informativo(s). La revisión solo ve lo registrado; no lee las fuentes.")
    st.dataframe(items, hide_index=True, width="stretch")
