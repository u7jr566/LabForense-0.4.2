from __future__ import annotations
import difflib, json, re, zipfile, zlib
from importlib import metadata
from pathlib import Path
from .store import APP_VERSION, LabError, Store
from .utils import safe_relative_path, sha256_bytes

class DocumentError(LabError): pass

TEXT_EXTENSIONS=(".txt",".srt",".vtt")
EXTRACTABLE_EXTENSIONS=(".pdf",".json",".docx")+TEXT_EXTENSIONS
MAX_DERIVED_CHARS=5_000_000
_MAX_XML_PART_BYTES=64*1024*1024
# El análisis del paquete recorre cada parte XML una sola vez: cortes por etiqueta y patrones acotados, sin «.*?» entre etiquetas.
# Un DOCX hostil o mal formado no debe poder multiplicar el tiempo (exp9: con «.*?» un archivo de 37 KB tardaba 2 minutos).
_T_RE=re.compile(rb"<w:t(?:\s[^>]{0,256})?>([^<]*)</w:t>")
_NUMID_RE=re.compile(rb'<w:numId\s+w:val="(\d+)"')
_STYLE_START_RE=re.compile(rb"<w:style(?=[\s>/])")
_STYLE_ID_RE=re.compile(rb'w:styleId="([^"]+)"')
_PSTYLE_RE=re.compile(rb'<w:pStyle w:val="([^"]*)"')
# Fallos que puede producir la lectura de un paquete ZIP dañado (CRC, flujo comprimido, cifrado, método no admitido).
_REPORT_ERRORS=(zipfile.BadZipFile,zlib.error,EOFError,NotImplementedError,RuntimeError,OSError,ValueError,LabError)

def _library_version(name: str) -> str:
    try: return f"{name} {metadata.version(name)}"
    except Exception: return f"{name} (versión desconocida)"

def _parts_with_text(xml: bytes, tag: bytes) -> int:
    """Cuenta los elementos <w:footnote>, <w:endnote> o <w:comment> que contienen texto (omite los separadores)."""
    count=0
    for chunk in xml.split(b"<"+tag+b" ")[1:]:
        body=chunk.split(b"</"+tag+b">",1)[0]
        if any(m.group(1).strip() for m in _T_RE.finditer(body)): count+=1
    return count

def _numbered(xml: bytes) -> int:
    """Cuenta propiedades de numeración automática activas (numId distinto de 0)."""
    total=0
    for chunk in xml.split(b"<w:numPr>")[1:]:
        ids=_NUMID_RE.findall(chunk.split(b"</w:numPr>",1)[0])
        if any(i.strip(b"0") for i in ids): total+=1  # sin int(): un numId de miles de cifras no debe provocar un error
    return total

def _numbered_style_ids(styles: bytes) -> set[bytes]:
    """Identificadores de los estilos que activan numeración automática (los <w:style .../> autocerrados no tienen contenido)."""
    found: set[bytes]=set()
    for chunk in _STYLE_START_RE.split(styles)[1:]:
        header,_,rest=chunk.partition(b">")
        if header.endswith(b"/"): continue
        ident=_STYLE_ID_RE.search(header)
        if ident and _numbered(rest.split(b"</w:style>",1)[0]): found.add(ident.group(1))
    return found

def _report_failed(exc: Exception) -> list[str]:
    """Si el análisis del paquete falla se dice, porque una lista vacía se leería como «no se omitió nada»."""
    return [f"No se pudo revisar el paquete DOCX en busca de contenido omitido ({type(exc).__name__}: {exc}). "
            "Que no haya otros avisos no indica que la extracción esté completa."]

def docx_extraction_report(path: str | Path) -> list[str]:
    """Avisos sobre contenido de un DOCX que ``extract_text`` NO recupera.

    Es una revisión heurística del XML del paquete (no ejecuta ni interpreta macros): detecta presencia, no garantiza
    que lo demás se haya extraído de forma completa. No modifica el archivo.
    """
    notes: list[str]=[]
    with zipfile.ZipFile(path) as zf:
        names=zf.namelist()
        def part(name: str) -> bytes:
            try: info=zf.getinfo(name)
            except KeyError: return b""
            return b"" if info.file_size>_MAX_XML_PART_BYTES else zf.read(name)
        body=part("word/document.xml")
        footnotes=_parts_with_text(part("word/footnotes.xml"),b"w:footnote")
        endnotes=_parts_with_text(part("word/endnotes.xml"),b"w:endnote")
        comments=_parts_with_text(part("word/comments.xml"),b"w:comment")
        header_footer=0
        for name in names:
            if re.fullmatch(r"word/(header|footer)\d*\.xml",name):
                if any(m.group(1).strip() for m in _T_RE.finditer(part(name))): header_footer+=1
        textboxes=body.count(b"<w:txbxContent")
        inserted=len(re.findall(rb"<w:ins\s",body)); deleted=len(re.findall(rb"<w:del\s",body))
        controls=len(re.findall(rb"<w:sdt[>\s]",body))
        numbered=_numbered(body)
        numbered_styles=_numbered_style_ids(part("word/styles.xml"))
        if numbered_styles: numbered+=sum(1 for m in _PSTYLE_RE.finditer(body) if m.group(1) in numbered_styles)
        tables=len(re.findall(rb"<w:tbl>",body))
    if footnotes: notes.append(f"Notas al pie con texto: {footnotes}. NO se extraen; el TXT no las contiene.")
    if endnotes: notes.append(f"Notas finales con texto: {endnotes}. NO se extraen.")
    if header_footer: notes.append(f"Encabezados o pies de página con texto: {header_footer} parte(s). NO se extraen.")
    if comments: notes.append(f"Comentarios: {comments}. NO se extraen.")
    if textboxes: notes.append(f"Cuadros de texto: aproximadamente {textboxes} (el recuento puede estar duplicado). Su texto NO se extrae.")
    if inserted or deleted: notes.append(f"Control de cambios: {inserted} inserción(es) y {deleted} eliminación(es). El texto insertado NO se extrae.")
    if controls: notes.append(f"Controles de contenido (w:sdt): {controls}. Su texto NO se extrae.")
    if numbered: notes.append(f"Numeración automática de Word en aproximadamente {numbered} párrafo(s): el número o la viñeta NO forman parte del texto extraído.")
    if tables: notes.append(f"Tablas: aproximadamente {tables}. Su texto se añade AL FINAL del TXT, no en su posición del documento.")
    return notes

def extract_text(store: Store, artifact_id: str) -> dict:
    artifact=store.get_artifact(artifact_id)
    verification=store.verify_artifact(artifact_id)
    if verification["status"]!="CORRECTO": raise DocumentError("El original no supera la verificación de SHA-256. Extracción bloqueada.")
    path=store.resolve_artifact(artifact); ext=artifact["extension"]
    pages=0; status="extraido"; parts=[]; warnings: list[str]=[]; library=None
    if ext in TEXT_EXTENSIONS:
        try: parts=[path.read_text(encoding="utf-8-sig",errors="strict")]
        except UnicodeDecodeError as exc:
            raise DocumentError(f"El archivo no está codificado en UTF-8 (byte inválido en la posición {exc.start}). "
                                "No se modificó el original; guarda una copia en UTF-8 e incorpórala como archivo nuevo.") from exc
    elif ext==".json":
        data=json.loads(path.read_text(encoding="utf-8-sig")); parts=[json.dumps(data,ensure_ascii=False,indent=2)]
    elif ext==".pdf":
        try: from pypdf import PdfReader
        except ImportError as exc: raise DocumentError("pypdf no está instalado; debe incluirse en la instalación inicial.") from exc
        library=_library_version("pypdf")
        reader=PdfReader(str(path),strict=True)
        if reader.is_encrypted: raise DocumentError("PDF cifrado: no se solicita ni se intenta evadir la contraseña.")
        pages=len(reader.pages)
        if pages>500: raise DocumentError("El PDF supera el límite de 500 páginas para extracción en esta versión.")
        empty=[]
        for n,page in enumerate(reader.pages,1):
            text=(page.extract_text() or "").strip()
            if not text: empty.append(n)
            parts.append(f"[[PAGE:{n}]]\n{text}")
        if not any(p.split("\n",1)[-1].strip() for p in parts): status="requiere_ocr"
        elif empty:
            shown=", ".join(str(n) for n in empty[:20])+(" …" if len(empty)>20 else "")
            warnings.append(f"{len(empty)} de {pages} página(s) sin texto extraíble (páginas: {shown}). Pueden ser imágenes escaneadas; esta versión no hace OCR.")
    elif ext==".docx":
        try: from docx import Document
        except ImportError as exc: raise DocumentError("python-docx no está instalado; debe incluirse en la instalación inicial.") from exc
        library=_library_version("python-docx")
        try:
            with zipfile.ZipFile(path) as zf:
                infos=zf.infolist()
                if len(infos)>10000 or sum(x.file_size for x in infos)>200*1024*1024:
                    raise DocumentError("DOCX con estructura comprimida excesiva; se bloquea por seguridad.")
        except zipfile.BadZipFile as exc: raise DocumentError("DOCX no es un ZIP válido.") from exc
        doc=Document(str(path)); parts=[p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows: parts.append(" | ".join(c.text.replace("\n"," ") for c in row.cells))
        try: warnings=docx_extraction_report(path)
        except _REPORT_ERRORS as exc: warnings=_report_failed(exc)
    else:
        raise DocumentError("La extracción textual admite TXT, SRT, VTT, JSON, PDF y DOCX. Para tablas use el módulo de análisis.")
    content="\n\n".join(parts)
    if len(content)>MAX_DERIVED_CHARS:
        raise DocumentError("La extracción supera 5 millones de caracteres; divida el documento en copias derivadas y registre el procedimiento.")
    extraction={"aplicacion":APP_VERSION,"biblioteca":library,"avisos":warnings}
    store.save_document_text(artifact_id,content,pages,status,extraction)
    return {"artifact_id":artifact_id,"filename":artifact["original_name"],"pages":pages,"characters":len(content),"status":status,"text":content,"warnings":warnings}

def extraction_warnings(store: Store, artifact_id: str) -> list[str]:
    """Vuelve a calcular los avisos de extracción a partir del original verificado (solo DOCX)."""
    artifact=store.get_artifact(artifact_id)
    if artifact["extension"]!=".docx" or store.verify_artifact(artifact_id)["status"]!="CORRECTO": return []
    try: return docx_extraction_report(store.resolve_artifact(artifact))
    except _REPORT_ERRORS as exc: return _report_failed(exc)

def read_extracted_text(store: Store, artifact_id: str) -> dict:
    """Lee el texto derivado solo si el original y el derivado coinciden con su SHA-256 registrado."""
    artifact=store.get_artifact(artifact_id)
    if store.verify_artifact(artifact_id)["status"]!="CORRECTO":
        raise DocumentError(f"El original {artifact['original_name']} no supera la verificación de integridad.")
    with store.connect() as c:
        r=c.execute("SELECT rel_path,pages,extracted_at_utc,sha256,status FROM document_text WHERE artifact_id=?",(artifact_id,)).fetchone()
    if not r: raise DocumentError(f"No existe texto extraído para {artifact['original_name']}.")
    rel=safe_relative_path(r["rel_path"]); cursor=store.root
    for part in rel.parts:
        cursor=cursor/part
        if cursor.is_symlink(): raise DocumentError("La ruta del texto derivado contiene un enlace simbólico.")
    resolved=(store.root/rel).resolve(strict=False)
    if store.root not in resolved.parents or not resolved.is_file():
        raise DocumentError("El texto derivado cambió; repetir extracción desde el original verificado.")
    data=resolved.read_bytes()
    if sha256_bytes(data)!=r["sha256"]:
        raise DocumentError("El texto derivado cambió; repetir extracción desde el original verificado.")
    return {"artifact":artifact,"text":data.decode("utf-8"),"data":data,"sha256":r["sha256"],"pages":r["pages"],
            "extracted_at_utc":r["extracted_at_utc"],"status":r["status"],"rel_path":rel.as_posix()}

def has_extracted_text(store: Store, artifact_id: str) -> bool:
    with store.connect() as c:
        return c.execute("SELECT 1 FROM document_text WHERE artifact_id=?",(artifact_id,)).fetchone() is not None

def compare_documents(store: Store, artifact_a: str, artifact_b: str) -> dict:
    left=read_extracted_text(store,artifact_a)["text"]; right=read_extracted_text(store,artifact_b)["text"]
    if len(left)>MAX_DERIVED_CHARS or len(right)>MAX_DERIVED_CHARS:
        raise DocumentError("La comparación supera el límite de 5 millones de caracteres por documento.")
    lines=list(difflib.unified_diff(left.splitlines(),right.splitlines(),fromfile=artifact_a,tofile=artifact_b,lineterm=""))
    return {"similarity_ratio":difflib.SequenceMatcher(a=left,b=right,autojunk=True).ratio(),"left_chars":len(left),"right_chars":len(right),"diff_lines":lines[:1000],
            "method":"difflib.SequenceMatcher + unified_diff","warning":"Comparación textual, no determina equivalencia jurídica ni semántica."}
