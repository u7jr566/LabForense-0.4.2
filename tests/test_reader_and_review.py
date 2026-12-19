"""Pruebas de la 0.4.2: lector del texto extraído, avisos de extracción y revisión de afirmaciones y huecos."""
from __future__ import annotations
import hashlib, io, json, shutil, subprocess, time, unicodedata, zipfile
import pytest
from app import reader
from app.documents import (DocumentError, compare_documents, docx_extraction_report, extract_text, extraction_warnings,
                           has_extracted_text, read_extracted_text)
from app.review import claim_matrix, review_gaps
from app.store import Store


# --------------------------------------------------------------------------------------------- lector (funciones puras)

def test_split_lines_counts_like_sed():
    assert reader.split_lines("") == []
    assert reader.split_lines("a") == ["a"]
    assert reader.split_lines("a\nb\n") == ["a", "b"]
    assert reader.split_lines("a\n\nb") == ["a", "", "b"]


@pytest.mark.skipif(shutil.which("sed") is None, reason="sed no está disponible")
def test_line_numbers_match_what_sed_prints(tmp_path):
    text = "uno\n\ndos con ñ\ntres\ncuatro"
    path = tmp_path / "texto.txt"; path.write_bytes(text.encode("utf-8"))
    lines = reader.split_lines(text)
    printed = subprocess.run(["sed", "-n", "2,4p", str(path)], capture_output=True, check=True).stdout.decode("utf-8")
    assert printed.split("\n")[:-1] == lines[1:4]


def test_numbered_view_clamps_the_range_and_pads_numbers():
    lines = [f"línea {n}" for n in range(1, 13)]
    body, first, last = reader.numbered_view(lines, 9, 10)
    assert (first, last) == (9, 12) and body.splitlines()[0] == " 9 | línea 9" and body.splitlines()[-1] == "12 | línea 12"
    assert reader.numbered_view(lines, 99, 5)[1:] == (12, 12)
    assert reader.numbered_view([], 1, 5) == ("", 0, 0)


def test_search_counts_occurrences_without_regex_or_case_and_flags_matches_that_differ_only_in_accents():
    lines = ["El Comité decidió.", "sin nada", "comité y COMITÉ; (a+b) literal"]
    found = reader.search_lines(lines, "comité")
    assert found["total_occurrences"] == 3 and found["lines_with_matches"] == 2 and [h["line"] for h in found["hits"]] == [1, 3]
    assert reader.search_lines(lines, "(a+b)")["total_occurrences"] == 1
    assert reader.search_lines(lines, "   ")["hits"] == []
    short = reader.search_lines(lines, "comité", max_hits=1)
    assert short["truncated"] is True and len(short["hits"]) == 1
    with pytest.raises(ValueError):
        reader.search_lines(lines, "x" * (reader.MAX_QUERY_CHARS + 1))
    # las tildes se distinguen; el aviso las ignora solo para avisar y no cambia lo que se muestra ni se cita
    accents = ["También se dijo", "señor y SEÑOR", "senor sin tilde"]
    assert reader.search_lines(accents, "tambien")["total_occurrences"] == 0 and reader.search_lines(accents, "también")["total_occurrences"] == 1
    assert reader.accent_hint(accents, "tambien") == {"total_occurrences": 1, "lines_with_matches": 1}
    assert reader.accent_hint(accents, "señor") == {"total_occurrences": 3, "lines_with_matches": 2}  # texto sin tilde frente a consulta con tilde y al revés
    assert reader.accent_hint(accents, "ausente") is None and reader.accent_hint(accents, "   ") is None
    decomposed = unicodedata.normalize("NFD", "también")
    assert reader.search_lines(accents, decomposed)["total_occurrences"] == 0 and reader.accent_hint(accents, decomposed)["total_occurrences"] == 1
    assert reader.fold_accents("Ñandú Über") == "nandu uber"
    with pytest.raises(ValueError):
        reader.accent_hint(accents, "x" * (reader.MAX_QUERY_CHARS + 1))


def test_pages_come_from_pdf_markers_and_appear_in_the_locator():
    lines = ["[[PAGE:1]]", "texto uno", "[[PAGE:2]]", "texto dos", "más dos"]
    assert reader.page_index(lines) == [1, 1, 2, 2, 2]
    where = reader.locator(lines, 2, 5, "ab" * 32)
    assert "líneas 2–5" in where and "páginas 1–2" in where and "abababababababab…" in where
    assert reader.locator(["a", "b"], 2, 2, "cd" * 32).startswith("Texto derivado, línea 2 [derivado SHA-256 cdcdcdcdcdcdcdcd")
    with pytest.raises(ValueError):
        reader.locator(["a"], 1, 2, "00")


def test_blocks_split_on_blank_lines():
    assert reader.blocks(["a", "b", "", "", "c", "", "d"]) == [(1, 2), (5, 5), (7, 7)]


def test_citation_carries_hashes_and_flags_truncation():
    lines = ["Primera", "Segunda"]
    cita = reader.citation_text("dictamen.docx", "1" * 64, "2" * 64, lines, 1, 2)
    assert "«Primera\nSegunda»" in cita and "1" * 64 in cita and "2" * 64 in cita and "líneas 1–2" in cita
    largo = reader.citation_text("d.txt", "1" * 64, "2" * 64, ["x" * (reader.MAX_QUOTE_CHARS + 50)], 1, 1)
    assert "cita recortada" in largo and "50 caracteres" in largo


# ----------------------------------------------------------------------------------- texto derivado verificado por SHA-256

def _txt_store(tmp_path, content="Primera línea\nsegunda línea forense\n\ntercera"):
    store = Store(tmp_path / "datos"); pid = store.create_project("Docs")
    artifact = store.ingest_bytes(pid, "nota.txt", content.encode("utf-8"))
    return store, pid, artifact["artifact_id"]


def test_read_extracted_text_returns_the_stored_bytes(tmp_path):
    store, pid, aid = _txt_store(tmp_path)
    assert not has_extracted_text(store, aid)
    with pytest.raises(DocumentError, match="No existe texto extraído"):
        read_extracted_text(store, aid)
    extract_text(store, aid)
    info = read_extracted_text(store, aid)
    assert has_extracted_text(store, aid) and info["text"] == "Primera línea\nsegunda línea forense\n\ntercera"
    assert hashlib.sha256(info["data"]).hexdigest() == info["sha256"]


def test_read_extracted_text_refuses_a_modified_derived_file(tmp_path):
    store, pid, aid = _txt_store(tmp_path)
    extract_text(store, aid)
    derived = store.root / read_extracted_text(store, aid)["rel_path"]
    derived.write_text("texto alterado a mano", encoding="utf-8")
    with pytest.raises(DocumentError, match="cambió"):
        read_extracted_text(store, aid)
    with pytest.raises(DocumentError, match="cambió"):
        compare_documents(store, aid, aid)


def test_extraction_event_records_versions_and_warnings_and_keeps_the_chain_valid(tmp_path):
    store, pid, aid = _txt_store(tmp_path)
    extract_text(store, aid)
    with store.connect() as c:
        details = json.loads(c.execute("SELECT details_json FROM activity_log WHERE action='DOCUMENT_TEXT_EXTRACTED'").fetchone()[0])
    assert details["extraction"]["aplicacion"] == "0.4.2" and details["extraction"]["avisos"] == []
    assert store.verify_log()["status"] == "VALIDA_SIN_ANCLA"


# ---------------------------------------------------------------------------------- avisos de lo que NO se extrae (DOCX/PDF)

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
FOOTNOTES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes {W}>'
             '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
             '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
             '<w:footnote w:id="1"><w:p><w:r><w:t>NOTA AL PIE UNO</w:t></w:r></w:p></w:footnote>'
             '<w:footnote w:id="2"><w:p><w:r><w:t>NOTA AL PIE DOS</w:t></w:r></w:p></w:footnote></w:footnotes>')
COMMENTS = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments {W}>'
            '<w:comment w:id="0" w:author="Ana"><w:p><w:r><w:t>COMENTARIO DE REVISION</w:t></w:r></w:p></w:comment></w:comments>')
BODY_EXTRA = ('<w:p><w:ins w:id="101" w:author="Ana" w:date="2026-01-01T00:00:00Z"><w:r><w:t>TEXTO INSERTADO</w:t></w:r></w:ins></w:p>'
              '<w:p><w:del w:id="102" w:author="Ana" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>TEXTO ELIMINADO</w:delText></w:r></w:del></w:p>'
              '<w:sdt><w:sdtContent><w:p><w:r><w:t>CONTENIDO EN CONTROL</w:t></w:r></w:p></w:sdtContent></w:sdt>'
              '<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><w:txbxContent><w:p><w:r><w:t>CUADRO DE TEXTO</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>'
              '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="5"/></w:numPr></w:pPr><w:r><w:t>PARRAFO NUMERADO DIRECTO</w:t></w:r></w:p>')


def _docx_bytes(complex_parts: bool) -> bytes:
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_paragraph("ANTES DE LA TABLA")
    table = doc.add_table(rows=1, cols=2); table.rows[0].cells[0].text = "celda A"; table.rows[0].cells[1].text = "celda B"
    doc.add_paragraph("DESPUES DE LA TABLA")
    doc.add_paragraph("PARRAFO CON ESTILO NUMERADO", style="List Number")
    if complex_parts:
        header = doc.sections[0].header; header.is_linked_to_previous = False; header.paragraphs[0].text = "ENCABEZADO DEL DOCUMENTO"
    raw = io.BytesIO(); doc.save(raw)
    if not complex_parts:
        return raw.getvalue()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw.getvalue())) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            content = zin.read(info.filename)
            if info.filename == "word/document.xml":
                content = content.replace(b"<w:sectPr", BODY_EXTRA.encode("utf-8") + b"<w:sectPr", 1)
            zout.writestr(info.filename, content)
        zout.writestr("word/footnotes.xml", FOOTNOTES); zout.writestr("word/comments.xml", COMMENTS)
    return out.getvalue()


def test_docx_with_hidden_parts_is_extracted_and_every_omission_is_reported(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("DOCX")
    aid = store.ingest_bytes(pid, "dictamen.docx", _docx_bytes(True))["artifact_id"]
    result = extract_text(store, aid)
    text = result["text"]
    # lo que la extracción por párrafos y tablas SÍ recupera
    assert "ANTES DE LA TABLA" in text and "DESPUES DE LA TABLA" in text and "celda A | celda B" in text and "PARRAFO NUMERADO DIRECTO" in text
    # lo que NO recupera (comprobado con python-docx de este entorno); si una versión futura lo recupera, los avisos deben revisarse
    for lost in ("NOTA AL PIE UNO", "NOTA AL PIE DOS", "COMENTARIO DE REVISION", "ENCABEZADO DEL DOCUMENTO", "TEXTO INSERTADO",
                 "TEXTO ELIMINADO", "CONTENIDO EN CONTROL", "CUADRO DE TEXTO"):
        assert lost not in text, lost
    assert text.index("DESPUES DE LA TABLA") < text.index("celda A | celda B")  # la tabla va al final, no en su lugar
    joined = "\n".join(result["warnings"])
    for expected in ("Notas al pie con texto: 2", "Comentarios: 1", "Encabezados o pies de página con texto: 1", "Cuadros de texto",
                     "1 inserción(es) y 1 eliminación(es)", "Controles de contenido (w:sdt): 1", "Numeración automática", "AL FINAL del TXT"):
        assert expected in joined, expected
    assert "aproximadamente 2 párrafo(s)" in joined  # uno con numeración directa y otro por el estilo «List Number»
    assert extraction_warnings(store, aid) == result["warnings"]
    with store.connect() as c:
        details = json.loads(c.execute("SELECT details_json FROM activity_log WHERE action='DOCUMENT_TEXT_EXTRACTED'").fetchone()[0])
    assert details["extraction"]["avisos"] == result["warnings"] and details["extraction"]["biblioteca"].startswith("python-docx ")


def test_plain_docx_has_no_hidden_parts_warnings_except_the_table_order(tmp_path):
    pytest.importorskip("docx")
    path = tmp_path / "simple.docx"
    import docx
    doc = docx.Document(); doc.add_paragraph("Solo texto."); doc.add_paragraph("Otro párrafo."); doc.save(path)
    assert docx_extraction_report(path) == []


def test_docx_report_does_not_modify_the_file(tmp_path):
    path = tmp_path / "x.docx"; path.write_bytes(_docx_bytes(True)); before = hashlib.sha256(path.read_bytes()).hexdigest()
    docx_extraction_report(path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


# ----------------------------------------------------------------------- DOCX hostiles: coste acotado y fallos visibles (exp9)

def _docx_with_parts(parts: dict[str, bytes]) -> bytes:
    """DOCX mínimo con partes reemplazadas o añadidas, para fabricar paquetes hostiles que python-docx sí abre."""
    docx = pytest.importorskip("docx")
    doc = docx.Document(); doc.add_paragraph("Texto normal.")
    raw = io.BytesIO(); doc.save(raw)
    pending = dict(parts); out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw.getvalue())) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info.filename, pending.pop(info.filename, zin.read(info.filename)))
        for name, content in pending.items(): zout.writestr(name, content)
    return out.getvalue()


def test_docx_report_stays_fast_with_a_hostile_but_well_formed_styles_part(tmp_path):
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
              + '<w:style w:type="paragraph" w:styleId="s"/>' * 20000 + '</w:styles>').encode()
    path = tmp_path / "hostil.docx"; path.write_bytes(_docx_with_parts({"word/styles.xml": styles}))
    started = time.perf_counter()
    assert docx_extraction_report(path) == []
    assert time.perf_counter() - started < 5  # con el patrón «.*?» anterior eran unos 70 s: coste cuadrático (exp9, caso A)


def test_docx_report_stays_fast_with_unclosed_text_runs_in_an_unreferenced_part(tmp_path):
    footnotes = b'<w:footnotes><w:footnote w:id="1">' + b"<w:t " * 40000 + b"</w:footnote></w:footnotes>"
    path = tmp_path / "mal_formado.docx"; path.write_bytes(_docx_with_parts({"word/footnotes.xml": footnotes}))
    started = time.perf_counter()
    assert docx_extraction_report(path) == []
    assert time.perf_counter() - started < 5  # con el patrón anterior eran unos 30 s: coste cuadrático (exp9, caso D)


def test_docx_report_counts_numbered_styles_ignores_empty_and_zero_ones_and_survives_a_huge_numid(tmp_path):
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
              '<w:style w:type="paragraph" w:styleId="Vacio"/>'
              '<w:style w:type="paragraph" w:styleId="Num"><w:pPr><w:numPr><w:numId w:val="3"/></w:numPr></w:pPr></w:style>'
              '<w:style w:type="paragraph" w:styleId="Cero"><w:pPr><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr></w:style>'
              '</w:styles>').encode()
    par = lambda style: f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    huge = f'<w:p><w:pPr><w:numPr><w:numId w:val="{"9" * 5000}"/></w:numPr></w:pPr><w:r><w:t>y</w:t></w:r></w:p>'  # int() lo rechaza (más de 4300 cifras)
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>'
                + par("Num") + par("Num") + par("Cero") + par("Vacio") + huge + '<w:sectPr/></w:body></w:document>').encode()
    path = tmp_path / "estilos.docx"; path.write_bytes(_docx_with_parts({"word/styles.xml": styles, "word/document.xml": document}))
    notes = docx_extraction_report(path)
    assert len(notes) == 1 and "aproximadamente 3 párrafo(s)" in notes[0]  # dos por el estilo «Num» y uno por el numId enorme


def test_docx_with_a_corrupt_unreferenced_part_is_still_extracted_and_says_the_review_failed(tmp_path):
    marker = b"<w:footnotes>PARTE-HUERFANA-PARA-PRUEBA-DE-CRC</w:footnotes>"
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_docx_with_parts({}))) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist(): zout.writestr(info.filename, zin.read(info.filename))
        zout.writestr(zipfile.ZipInfo("word/footnotes.xml"), marker, compress_type=zipfile.ZIP_STORED)
    raw = bytearray(out.getvalue()); raw[raw.find(marker) + 20] ^= 0x01  # un bit alterado: el CRC registrado ya no coincide
    store = Store(tmp_path / "datos"); pid = store.create_project("CRC")
    aid = store.ingest_bytes(pid, "corrupto.docx", bytes(raw))["artifact_id"]
    result = extract_text(store, aid)
    assert "Texto normal." in result["text"]
    assert len(result["warnings"]) == 1
    assert "No se pudo revisar el paquete DOCX" in result["warnings"][0] and "BadZipFile" in result["warnings"][0]
    assert extraction_warnings(store, aid) == result["warnings"]  # la interfaz tampoco muestra «sin avisos»
    with store.connect() as c:
        details = json.loads(c.execute("SELECT details_json FROM activity_log WHERE action='DOCUMENT_TEXT_EXTRACTED'").fetchone()[0])
    assert details["extraction"]["avisos"] == result["warnings"]  # y queda registrado en la bitácora encadenada


def test_pdf_with_some_empty_pages_reports_which_ones(tmp_path):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    raw = io.BytesIO(); c = canvas.Canvas(raw)
    c.drawString(72, 720, "Texto de la página uno"); c.showPage(); c.showPage(); c.drawString(72, 720, "Texto de la página tres"); c.save()
    store = Store(tmp_path / "datos"); pid = store.create_project("PDF")
    aid = store.ingest_bytes(pid, "mixto.pdf", raw.getvalue())["artifact_id"]
    result = extract_text(store, aid)
    assert result["status"] == "extraido" and result["pages"] == 3
    assert len(result["warnings"]) == 1 and "1 de 3 página(s) sin texto extraíble (páginas: 2)" in result["warnings"][0]


def test_pdf_with_no_text_at_all_is_marked_as_needing_ocr(tmp_path):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    raw = io.BytesIO(); c = canvas.Canvas(raw); c.showPage(); c.save()
    store = Store(tmp_path / "datos"); pid = store.create_project("PDF")
    aid = store.ingest_bytes(pid, "escaneo.pdf", raw.getvalue())["artifact_id"]
    assert extract_text(store, aid)["status"] == "requiere_ocr"


# --------------------------------------------------------------------------------------- matriz de afirmaciones y huecos

def _codes(items, fragment=""):
    return {(i["codigo"], i["nivel"]) for i in items if fragment in i["elemento"]}


def test_review_flags_each_registered_inconsistency(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Caso")
    s1 = store.add_source(pid, "Informe del organismo", dependency_group="ORG-1")
    s2 = store.add_source(pid, "Nota de prensa que repite el informe", dependency_group="ORG-1")
    s3 = store.add_source(pid, "Documento independiente", dependency_group="OTRO")
    art = store.ingest_bytes(pid, "a.txt", b"texto a")["artifact_id"]; store.ingest_bytes(pid, "suelto.txt", b"texto suelto")
    sin_pruebas = store.add_claim(pid, "Afirmación verificada sin nada", status="A", confidence="ALTA")
    eco = store.add_claim(pid, "Corroborada solo por el mismo origen", status="B", confidence="MEDIA", justification="dos fuentes")
    store.add_claim_evidence(eco, s1, None, "p. 3", "apoya"); store.add_claim_evidence(eco, s2, None, "párrafo 2", "apoya")
    conflicto = store.add_claim(pid, "Hay pruebas a favor y en contra", status="C", confidence="BAJA", justification="x")
    store.add_claim_evidence(conflicto, s1, art, "línea 4", "apoya"); store.add_claim_evidence(conflicto, s3, None, "p. 9", "contradice")
    contrario = store.add_claim(pid, "Hecho con prueba solo en contra", status="A", confidence="MEDIA", justification="x")
    store.add_claim_evidence(contrario, s3, None, "p. 1", "contradice")
    falsa = store.add_claim(pid, "Contradicha sin prueba en contra", status="F", confidence="MEDIA", justification="x")
    store.add_claim_evidence(falsa, s1, None, "p. 1", "contexto")
    ach = store.add_claim(pid, "Afirmación con ACH pobre", status="D", confidence="BAJA", justification="x")
    h1 = store.add_hypothesis(pid, "H1 error"); store.add_hypothesis(pid, "H2 sin filas")
    store.add_ach_row(ach, h1, "dato 1", "no_discriminante", "no distingue", "")
    store.add_gap(pid, "¿Existe la fuente primaria?")
    items = review_gaps(store, pid)
    def has(code: str, fragment: str) -> bool:
        return any(i["codigo"] == code and fragment in i["elemento"] for i in items)
    assert has("AFIRMACION_SIN_EVIDENCIA", "verificada sin nada") and has("CONFIANZA_ALTA_SIN_JUSTIFICACION", "verificada sin nada")
    assert has("CORROBORACION_NO_INDEPENDIENTE", "mismo origen")
    assert has("EVIDENCIA_EN_CONFLICTO", "a favor y en contra")
    assert has("SIN_EVIDENCIA_QUE_APOYE", "solo en contra") and has("CLASIFICACION_CON_EVIDENCIA_CONTRARIA", "solo en contra")
    assert has("CONTRADICHO_SIN_EVIDENCIA_CONTRARIA", "sin prueba en contra")
    assert has("UNA_SOLA_HIPOTESIS_EN_ACH", "ACH pobre") and has("SIN_EVIDENCIA_DISCRIMINANTE", "ACH pobre") and has("ACH_SIN_QUE_CAMBIARIA", "ACH pobre")
    codes = {i["codigo"] for i in items}
    assert {"HIPOTESIS_SIN_FILAS_ACH", "ARCHIVO_SIN_VINCULAR", "DATOS_PENDIENTES"} <= codes
    assert [i["nivel"] for i in items] == sorted((i["nivel"] for i in items), key=lambda n: 0 if n == "revisar" else 1)
    assert "no prueba independencia real" in next(i["detalle"] for i in items if i["codigo"] == "CORROBORACION_NO_INDEPENDIENTE")


def test_review_is_quiet_when_two_independent_sources_and_a_discriminating_ach_exist(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Limpio")
    s1 = store.add_source(pid, "Fuente uno", dependency_group="G1"); s2 = store.add_source(pid, "Fuente dos", dependency_group="G2")
    art = store.ingest_bytes(pid, "a.txt", b"texto a")["artifact_id"]
    claim = store.add_claim(pid, "Afirmación bien respaldada", status="B", confidence="ALTA", justification="dos orígenes distintos")
    store.add_claim_evidence(claim, s1, art, "línea 2", "apoya"); store.add_claim_evidence(claim, s2, None, "p. 4", "apoya")
    h1 = store.add_hypothesis(pid, "H1"); h2 = store.add_hypothesis(pid, "H2")
    store.add_ach_row(claim, h1, "dato", "consistente", "ok", "un documento oficial distinto"); store.add_ach_row(claim, h2, "dato", "inconsistente", "no cuadra", "un documento oficial distinto")
    assert review_gaps(store, pid) == []


def test_artifact_link_resolves_the_dependency_group_through_its_source(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Grupos")
    art = store.ingest_bytes(pid, "copia.txt", b"x")["artifact_id"]
    source = store.add_source(pid, "Origen único", dependency_group="MISMO", artifact_id=art)
    other = store.add_source(pid, "Otra fuente del mismo grupo", dependency_group="mismo")
    claim = store.add_claim(pid, "Dos enlaces, un solo origen", status="B", confidence="MEDIA", justification="x")
    store.add_claim_evidence(claim, None, art, "l. 1", "apoya"); store.add_claim_evidence(claim, other, None, "p. 2", "apoya")
    assert source and "CORROBORACION_NO_INDEPENDIENTE" in {i["codigo"] for i in review_gaps(store, pid)}


def test_claim_matrix_lists_support_and_contradiction_with_locators(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Matriz")
    s1 = store.add_source(pid, "Dictamen"); s2 = store.add_source(pid, "Respuesta del Estado")
    claim = store.add_claim(pid, "El Comité cuestionó la independencia judicial", status="B", confidence="MEDIA", justification="párrafos citados")
    store.add_claim_evidence(claim, s1, None, "párrafos 10.4–10.7", "apoya"); store.add_claim_evidence(claim, s2, None, "párrafo 10.3", "contradice")
    store.add_claim(pid, "Otra afirmación sin pruebas")
    first, second = claim_matrix(store, pid)
    assert first["n_apoya"] == 1 and first["n_contradice"] == 1 and "Dictamen — párrafos 10.4–10.7" in first["evidencia que apoya"]
    assert "Respuesta del Estado — párrafo 10.3" in first["evidencia que contradice"] and second["n_apoya"] == 0
