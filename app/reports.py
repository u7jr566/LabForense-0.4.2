from __future__ import annotations
import csv, html, io, json
from pathlib import Path
import uuid
from .store import APP_VERSION, Store
from .utils import utc_now, sha256_bytes


def build_report(store: Store, project_id: str, report_run_id: str | None = None) -> dict:
    project=store.get_project(project_id)
    artifacts=store.list_artifacts(project_id); sources=store.list_sources(project_id)
    claims=store.list_claims(project_id); hypotheses=store.list_hypotheses(project_id)
    gaps=store.list_gaps(project_id); runs=store.list_runs(project_id)
    evidence=store.list_claim_evidence(project_id); ach=store.list_ach_rows(project_id)
    with store.connect() as connection:
        outputs=[dict(r) for r in connection.execute("SELECT output_id,run_id,filename,kind,size_bytes,sha256,created_at_utc FROM outputs WHERE project_id=? ORDER BY created_at_utc",(project_id,)).fetchall()]
    return {"schema":"labforense/report/1","report_run_id":report_run_id,"generated_at_utc":utc_now(),"application_version":APP_VERSION,
            "project":project,"overview":store.project_overview(project_id),"artifacts":artifacts,"sources":sources,
            "claims":claims,"hypotheses":hypotheses,"claim_evidence":evidence,"ach_rows":ach,
            "missing_data":gaps,"outputs":outputs,
            "runs":[{"run_id":r["run_id"],"kind":r["kind"],"title":r["title"],"created_at_utc":r["created_at_utc"],"manifest":json.loads(r["manifest_json"])} for r in runs],
            "limitations":["Este informe es técnico y reproducible; no certifica autenticidad, autoría, veracidad, cadena de custodia legal ni admisibilidad.",
                           "La fecha UTC corresponde al reloj del sistema; no es un sello temporal externo.",
                           "Las fuentes registradas no se consideran verificadas en línea salvo que exista evidencia independiente documentada."]}

def to_json(report: dict) -> bytes:
    return (json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True,default=str)+"\n").encode("utf-8")

def to_markdown(report: dict) -> bytes:
    p=report["project"]
    lines=[f"# Informe de investigación: {p['name']}","",f"**Identificador de informe:** `{report.get('report_run_id') or 'no asignado'}`",f"**Formato:** {report.get('report_format','no indicado')}",f"**Generado (UTC):** {report['generated_at_utc']}",f"**Disciplina:** {p['discipline']}",
           f"**Jurisdicción:** {p['jurisdiction']}",f"**Periodo:** {p['period']}","", "## Objetivo",p["objective"] or p["description"] or "No declarado.","",
           "## Resumen de elementos"]
    for k,v in report["overview"].items(): lines.append(f"- {k}: {v}")
    lines += ["", "## Archivos y hashes"]
    for a in report["artifacts"]: lines.append(f"- `{a['original_name']}` — SHA-256 `{a['sha256']}` — {a['size_bytes']} bytes — {a['extension']}")
    lines += ["", "## Fuentes"]
    for s in report["sources"]:
        lines.append(f"- **{s['title']}** ({s['institution']}). URL: {s['url_original'] or 'no registrada'}. Consultada: {s['consulted_date'] or 'no indicada'}. Limitaciones: {s['limitations'] or 'no registradas'}")
    lines += ["", "## Afirmaciones"]
    for c in report["claims"]: lines.append(f"- **[{c['status']}]** {c['statement']} — confianza declarada: {c['confidence']}. Justificación: {c['justification'] or 'no registrada'}")
    lines += ["", "## Vínculos de evidencia"]
    for e in report["claim_evidence"]:
        lines.append(f"- Afirmación: {e['statement']} | Fuente: {e.get('source_title') or 'no indicada'} | Archivo: {e.get('original_name') or 'no indicado'} | Localizador: {e.get('locator') or 'no indicado'} | Relación: {e['relation']} | Nota: {e.get('note') or ''}")
    lines += ["", "## Hipótesis"]
    for h in report["hypotheses"]: lines.append(f"- **{h['label']}**: {h['description']}")
    lines += ["", "## Matriz ACH"]
    for a in report["ach_rows"]:
        lines.append(f"- Afirmación: {a['statement']} | Hipótesis: {a['hypothesis_label']} | Evidencia: {a['evidence_label']} | Evaluación: {a['assessment']} | Explicación: {a['explanation']} | Qué cambiaría la evaluación: {a['what_changes']}")
    lines += ["", "## Datos faltantes"]
    for g in report["missing_data"]: lines.append(f"- [{g['status']}] {g['question']} — {g['why_needed']}")
    lines += ["", "## Derivados e informes registrados"]
    for o in report["outputs"]: lines.append(f"- `{o['filename']}` — {o['kind']} — SHA-256 `{o['sha256']}` — {o['size_bytes']} bytes")
    lines += ["", "## Ejecuciones reproducibles"]
    for r in report["runs"]: lines.append(f"- `{r['run_id']}` {r['kind']}: {r['title']} — {r['created_at_utc']}")
    lines += ["", "## Limitaciones"]
    lines += [f"- {x}" for x in report["limitations"]]
    return ("\n".join(lines)+"\n").encode("utf-8")

def to_csv(report: dict) -> bytes:
    buffer=io.StringIO(newline="")
    writer=csv.writer(buffer)
    def safe_cell(value):
        text="" if value is None else str(value)
        probe=text.lstrip(" \t\r\n")
        if probe.startswith(("=","+","-","@","＝","＋","－","＠","\t","\r","\n")):
            return "\t"+text
        return text
    writer.writerow(["record_type","id","title","status","summary","sha256","created_at_utc"])
    writer.writerow([safe_cell(x) for x in ["report",report.get("report_run_id",""),report["project"]["name"],report.get("report_format",""),report.get("schema",""),"",report["generated_at_utc"]]])
    for a in report["artifacts"]:
        writer.writerow([safe_cell(x) for x in ["artifact",a["artifact_id"],a["original_name"],"preserved",a["extension"],a["sha256"],a["ingested_at_utc"]]])
    for s in report["sources"]:
        writer.writerow([safe_cell(x) for x in ["source",s["source_id"],s["title"],"registered",s["url_original"],"",s["created_at_utc"]]])
    for c in report["claims"]:
        writer.writerow([safe_cell(x) for x in ["claim",c["claim_id"],c["statement"],c["status"],c["justification"],"",c["created_at_utc"]]])
    for e in report["claim_evidence"]:
        writer.writerow([safe_cell(x) for x in ["claim_evidence",e["link_id"],e["statement"],e["relation"],e.get("locator",""),e.get("source_title") or e.get("original_name") or "",e["created_at_utc"]]])
    for a in report["ach_rows"]:
        writer.writerow([safe_cell(x) for x in ["ach",a["ach_id"],a["statement"],a["assessment"],a["explanation"],a["hypothesis_label"],a["created_at_utc"]]])
    for g in report["missing_data"]:
        writer.writerow([safe_cell(x) for x in ["data_gap",g["gap_id"],g["question"],g["status"],g["why_needed"],"",g["created_at_utc"]]])
    for r in report["runs"]:
        writer.writerow([safe_cell(x) for x in ["run",r["run_id"],r["title"],r["kind"],r["manifest"].get("schema",""),"",r["created_at_utc"]]])
    return buffer.getvalue().encode("utf-8-sig")

def to_html(report: dict) -> bytes:
    md=to_markdown(report).decode("utf-8")
    # Lightweight escaped HTML; Markdown remains readable as preformatted text without extra deps.
    body=html.escape(md)
    page=f"<!doctype html><html lang='es'><meta charset='utf-8'><title>Informe LabForense</title><style>body{{font:15px system-ui;max-width:1050px;margin:2rem auto;padding:0 1rem;line-height:1.5}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style><body><pre>{body}</pre></body></html>"
    return page.encode("utf-8")

def to_pdf(report: dict) -> bytes:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Preformatted
        from reportlab.lib.units import mm
    except ImportError as exc:
        raise RuntimeError("ReportLab debe estar incluido en la instalación inicial.") from exc
    import io
    buffer=io.BytesIO(); doc=SimpleDocTemplate(buffer,pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=18*mm,bottomMargin=18*mm)
    styles=getSampleStyleSheet(); story=[Paragraph("Informe LabForense",styles["Title"]),Spacer(1,8)]
    story.append(Preformatted(to_markdown(report).decode("utf-8"),styles["Code"],maxLineLength=110))
    doc.build(story); return buffer.getvalue()

def save_report_bundle(store: Store, project_id: str) -> tuple[str,dict[str,bytes],dict]:
    """Create every included format under one report execution ID and common source snapshot."""
    run_id=uuid.uuid4().hex
    report=build_report(store,project_id,run_id)
    mapping={"md":to_markdown,"json":to_json,"csv":to_csv,"html":to_html,"pdf":to_pdf}
    payloads={}
    for fmt,renderer in mapping.items():
        format_report={**report,"report_format":fmt}
        payloads[fmt]=renderer(format_report)
    hashes={fmt:{"sha256":sha256_bytes(payload),"bytes":len(payload)} for fmt,payload in payloads.items()}
    store.record_run(project_id,"report_bundle","Paquete de informes reproducibles",{"formats":list(mapping)},
                     {"report_run_id":run_id,"formats":hashes},
                     {"report_schema":report["schema"],"limitations":report["limitations"]},run_id=run_id)
    out_dir=store._project_dir(project_id)/"reports"; out_dir.mkdir(parents=True,exist_ok=True)
    for fmt,payload in payloads.items():
        out=out_dir/f"informe_{run_id}.{fmt}"
        out.write_bytes(payload)
        store.register_output(project_id,run_id,out,"report_"+fmt)
    return run_id,payloads,report


def save_report(store: Store, project_id: str, fmt: str) -> tuple[str,bytes,dict]:
    """Compatibility helper: generate the complete bundle and return one selected format."""
    if fmt not in {"md","json","csv","html","pdf"}: raise ValueError("Formato no admitido.")
    run_id,payloads,report=save_report_bundle(store,project_id)
    return run_id,payloads[fmt],{**report,"report_format":fmt}
