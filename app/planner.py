from __future__ import annotations
import json, re
from pathlib import Path
from typing import Any

CATALOG_PATH=Path(__file__).resolve().parents[1]/"data"/"source_catalog.json"

def load_catalog(path: Path | None = None) -> dict:
    path = path or CATALOG_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def build_plan(question: str, discipline: str="General", jurisdiction: str="Ecuador", period: str="", entity: str="",
               evidence_type: str="datos estadísticos", expected_format: str="CSV/PDF", catalog: dict | None=None) -> dict:
    q=question.strip()
    if len(q)<8: raise ValueError("Describe la pregunta con al menos 8 caracteres.")
    cat=catalog or load_catalog(); tokens=set(re.findall(r"[a-záéíóúñ0-9]{3,}",q.casefold()))
    ranked=[]
    for source in cat.get("sources",[]):
        score=0; reasons=[]
        if jurisdiction.casefold() in [x.casefold() for x in source.get("jurisdictions",[])]: score+=4; reasons.append("cobertura geográfica coincidente")
        elif "Internacional" in source.get("jurisdictions",[]): score+=1
        if discipline.casefold() in [x.casefold() for x in source.get("disciplines",[])]: score+=4; reasons.append("competencia temática declarada en el catálogo")
        tags={str(x).casefold() for x in source.get("tags",[])}
        overlap=sorted(tokens & tags)
        if overlap: score+=min(5,len(overlap)); reasons.append("coincidencia de términos: "+", ".join(overlap))
        if score: ranked.append({"source":source,"score":score,"why":reasons})
    ranked.sort(key=lambda x:(-x["score"],x["source"].get("name","")))
    ranked=ranked[:8]
    subjects=[x for x in [entity,period,jurisdiction,discipline,evidence_type] if x]
    base=" ".join(subjects)
    queries=[]
    terms=f'"{q}"' if " " in q else q
    queries.append({"purpose":"Búsqueda general","query":f'{terms} {base}'.strip()})
    for item in ranked[:5]:
        s=item["source"]; domain=s.get("domain","")
        if domain: queries.append({"purpose":f"Buscar dentro de {s['name']}","query":f'site:{domain} {terms} {period} {evidence_type}'.strip()})
    ext="csv" if "csv" in expected_format.casefold() else "pdf"
    queries.append({"purpose":"Buscar documentos descargables", "query":f'{terms} {base} filetype:{ext}'.strip()})
    subquestions=[
        f"¿Cuál es la definición operativa de {q}?",
        f"¿Qué institución o autor produjo la información y con qué metodología?",
        f"¿Qué periodo y cobertura geográfica representan los datos?",
        f"¿Qué variables, documentos o indicadores permiten responder la pregunta?",
        "¿Qué fuentes independientes podrían corroborar o contradecir los resultados?",
        "¿Qué datos faltan y qué sesgos o restricciones de acceso existen?"
    ]
    gaps=[{"question":"Identificar la definición operativa y los criterios de inclusión.","why":"Evita mezclar conceptos o poblaciones diferentes."},
          {"question":"Obtener metodología, diccionario de variables y cobertura temporal.","why":"Permite evaluar comparabilidad y sesgos."},
          {"question":"Buscar al menos una fuente independiente o una explicación alternativa.","why":"Reduce el riesgo de corroboración circular."},
          {"question":"Registrar licencias, restricciones y fecha de consulta.","why":"Determina si el material puede reutilizarse y bajo qué condiciones."}]
    return {"question":q,"discipline":discipline,"jurisdiction":jurisdiction,"period":period,"entity":entity,
            "evidence_type":evidence_type,"expected_format":expected_format,"recommended_sources":ranked,
            "search_queries":queries,"subquestions":subquestions,"suggested_gaps":gaps,
            "notice":"Plan determinista generado desde un catálogo local. No se consultó Internet ni se verificó la disponibilidad actual de las URLs. Las recomendaciones son propuestas editables, no garantías de autoridad o veracidad."}
