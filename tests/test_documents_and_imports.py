from __future__ import annotations
import json, tempfile
from pathlib import Path
import pytest
from app.store import Store
from app.tabular import load_table, DataError
from app.documents import extract_text


def test_csv_and_json_ingestion_load(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Tablas")
    csv=b"codigo,valor\n00123,10\n00124,20\n"
    a=s.ingest_bytes(pid,"muestra.csv",csv)
    table=load_table(s.resolve_artifact(a),".csv")
    assert table.rows[0][0]=="00123" and len(table.rows)==2
    data=json.dumps([{"id":1,"obj":{"x":"a"}},{"id":2,"obj":{"x":"b"}}]).encode()
    b=s.ingest_bytes(pid,"muestra.json",data)
    jt=load_table(s.resolve_artifact(b),".json")
    assert jt.columns==["id","obj.x"] and jt.rows[1][1]=="b"


def test_xlsx_ingestion_when_openpyxl_present(tmp_path):
    openpyxl=pytest.importorskip("openpyxl")
    from io import BytesIO
    w=openpyxl.Workbook(); ws=w.active; ws.append(["codigo","monto"]); ws.append(["00123",10]); b=BytesIO(); w.save(b)
    s=Store(tmp_path/"data"); pid=s.create_project("XLSX"); a=s.ingest_bytes(pid,"test.xlsx",b.getvalue())
    table=load_table(s.resolve_artifact(a),".xlsx")
    assert table.rows[0][0]=="00123"


def test_txt_document_extraction_is_derivative(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Docs")
    raw=b"Primera linea\nsegunda linea con palabra forense\n"
    a=s.ingest_bytes(pid,"nota.txt",raw)
    doc=extract_text(s,a["artifact_id"])
    assert doc["characters"]>10 and s.verify_artifact(a["artifact_id"])["status"]=="CORRECTO"
    hits=s.search_document_text(pid,"forense")
    assert hits and hits[0]["filename"]=="nota.txt"


def test_xlsx_formula_is_preserved_as_text_not_evaluated(tmp_path):
    openpyxl=pytest.importorskip("openpyxl")
    from io import BytesIO
    w=openpyxl.Workbook(); ws=w.active; ws.append(["id","formula"]); ws.append(["001","=1+1"])
    b=BytesIO(); w.save(b)
    path=tmp_path/"formula.xlsx"; path.write_bytes(b.getvalue())
    table=load_table(path,".xlsx")
    assert table.rows[0][1]=="=1+1"
    assert table.warnings and "no se ejecutaron" in table.warnings[0]


def test_pdf_extraction_preserves_page_markers(tmp_path):
    reportlab=pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    from io import BytesIO
    buff=BytesIO(); c=canvas.Canvas(buff); c.drawString(72,720,"Texto de página uno"); c.showPage(); c.drawString(72,720,"Texto de página dos"); c.save()
    s=Store(tmp_path/"data"); pid=s.create_project("PDF")
    a=s.ingest_bytes(pid,"documento.pdf",buff.getvalue())
    result=extract_text(s,a["artifact_id"])
    assert result["pages"]==2 and result["status"]=="extraido"
    hits=s.search_document_text(pid,"página dos")
    assert hits and hits[0]["page"]==2


def test_cell_limit_and_duplicate_header_rejection(tmp_path,monkeypatch):
    import app.tabular as tabular
    monkeypatch.setattr(tabular,"MAX_CELLS",3)
    path=tmp_path/"wide.csv"; path.write_text("a,b\n1,2\n3,4\n",encoding="utf-8")
    with pytest.raises(DataError,match="celdas"):
        load_table(path,".csv")
    path.write_text("ID,id\n1,2\n",encoding="utf-8")
    with pytest.raises(DataError,match="duplicado"):
        load_table(path,".csv")


def test_numeric_parser_rejects_misplaced_currency_and_thousands_in_fraction():
    from app.tabular import parse_decimal
    with pytest.raises(DataError): parse_decimal("1$2",".","",allow_currency=True)
    with pytest.raises(DataError): parse_decimal("1.2.34",",",".")
    assert str(parse_decimal("-$1,234.50",".",",",allow_currency=True))=="-1234.50"


def test_pearson_significance_is_not_a_probability_of_hypothesis():
    from app.tabular import pearson_significance
    result=pearson_significance([1,2,3,4,5],[2,1,4,3,5])
    assert result["n"]==5 and 0<=result["p_value_two_tailed"]<=1
    assert "no es la probabilidad" in result["warning"]


def test_verified_table_profile_checks_hash_before_and_after(tmp_path):
    import hashlib
    from app.tabular import load_and_profile_verified, DataError
    path=tmp_path/"verified.csv"; data=b"id,value\n001,10\n002,20\n"
    path.write_bytes(data); digest=hashlib.sha256(data).hexdigest()
    table,profile=load_and_profile_verified(path,digest,".csv")
    assert table.rows[0][0]=="001" and profile["rows"]==2
    path.write_bytes(data+b"003,30\n")
    with pytest.raises(DataError,match="cambió antes"):
        load_and_profile_verified(path,digest,".csv")


def test_docx_text_extraction_is_local_derivative(tmp_path):
    docx=pytest.importorskip("docx")
    from docx import Document
    from io import BytesIO
    buffer=BytesIO(); document=Document(); document.add_paragraph("Informe sintético de investigación"); document.save(buffer)
    s=Store(tmp_path/"data"); pid=s.create_project("DOCX")
    artifact=s.ingest_bytes(pid,"informe.docx",buffer.getvalue())
    extracted=extract_text(s,artifact["artifact_id"])
    assert "investigación" in extracted["text"]
    assert s.verify_artifact(artifact["artifact_id"])["status"]=="CORRECTO"


def test_scanned_pdf_is_marked_ocr_required_without_invoking_ocr(tmp_path):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    from io import BytesIO
    buffer=BytesIO(); pdf=canvas.Canvas(buffer); pdf.drawString(72,720," "); pdf.showPage(); pdf.save()
    s=Store(tmp_path/"data"); pid=s.create_project("PDF escaneado")
    artifact=s.ingest_bytes(pid,"escaneado.pdf",buffer.getvalue())
    result=extract_text(s,artifact["artifact_id"])
    assert result["status"]=="requiere_ocr"
    assert "ocr" in result["status"]
