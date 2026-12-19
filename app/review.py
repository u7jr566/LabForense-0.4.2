"""Revisión de afirmaciones y huecos: solo lectura, determinista y sin red.

Orientación para quien investiga: señala lo que *está registrado* (o falta registrar) en afirmaciones, evidencias,
hipótesis y matriz ACH. No decide qué vale como prueba ni si una afirmación es verdadera, y no sustituye la lectura de
las fuentes. Que no aparezca ningún aviso no significa que el análisis esté completo.
"""
from __future__ import annotations
from collections import defaultdict
from typing import Any

SUPPORT = "apoya"
CONTRADICT = "contradice"
NON_DISCRIMINATING = ("no_discriminante", "no_disponible")


def _short(text: str, size: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[:size - 1] + "…"


def _link_label(link: dict[str, Any]) -> str:
    who = link.get("original_name") or link.get("source_title") or "(sin nombre)"
    where = (link.get("locator") or "").strip() or "sin localizador"
    return f"{who} — {where}"


def claim_matrix(store, project_id: str) -> list[dict]:
    """Una fila por afirmación con la evidencia registrada a favor, en contra y de otro tipo, con su localizador."""
    links_by_claim: dict[str, list[dict]] = defaultdict(list)
    for link in store.list_claim_evidence(project_id):
        links_by_claim[link["claim_id"]].append(link)
    rows = []
    for claim in reversed(store.list_claims(project_id)):  # orden de registro
        links = links_by_claim.get(claim["claim_id"], [])
        support = [e for e in links if e["relation"] == SUPPORT]
        against = [e for e in links if e["relation"] == CONTRADICT]
        other = [e for e in links if e["relation"] not in (SUPPORT, CONTRADICT)]
        rows.append({
            "id": claim["claim_id"][:8],
            "afirmación": claim["statement"],
            "alcance": claim.get("scope", ""),
            "clasificación": claim["status"],
            "confianza": claim["confidence"],
            "n_apoya": len(support), "n_contradice": len(against), "n_otras": len(other),
            "evidencia que apoya": "; ".join(_link_label(e) for e in support),
            "evidencia que contradice": "; ".join(_link_label(e) for e in against),
            "otras (contexto, procedencia…)": "; ".join(f"{e['relation']}: {_link_label(e)}" for e in other),
            "justificación": claim.get("justification", ""),
        })
    return rows


def _group_key(link: dict, sources: dict[str, dict], artifacts: dict[str, dict]) -> str:
    """Origen de una evidencia: la fuente enlazada, o la fuente asociada al archivo (en cualquiera de los dos sentidos)."""
    artifact_id = link.get("artifact_id") or ""
    source_id = link.get("source_id") or (artifacts.get(artifact_id) or {}).get("source_id")
    if not source_id and artifact_id:
        source_id = next((s["source_id"] for s in sources.values() if s.get("artifact_id") == artifact_id), None)
    if source_id:
        group = (sources.get(source_id) or {}).get("dependency_group", "").strip().casefold()
        return f"grupo:{group}" if group else f"fuente:{source_id}"
    return f"archivo:{link.get('artifact_id')}"


def review_gaps(store, project_id: str) -> list[dict]:
    """Lista de puntos a revisar: ``nivel`` es «revisar» (posible incoherencia) o «info» (dato que falta o puede completarse)."""
    claims = list(reversed(store.list_claims(project_id)))
    hypotheses = store.list_hypotheses(project_id)
    ach_rows = store.list_ach_rows(project_id)
    evidence = store.list_claim_evidence(project_id)
    sources = {s["source_id"]: s for s in store.list_sources(project_id)}
    artifacts_list = store.list_artifacts(project_id)
    artifacts = {a["artifact_id"]: a for a in artifacts_list}
    links_by_claim: dict[str, list[dict]] = defaultdict(list)
    for link in evidence:
        links_by_claim[link["claim_id"]].append(link)
    ach_by_claim: dict[str, list[dict]] = defaultdict(list)
    for row in ach_rows:
        ach_by_claim[row["claim_id"]].append(row)

    found: list[dict] = []

    def add(level: str, code: str, element: str, detail: str) -> None:
        found.append({"nivel": level, "codigo": code, "elemento": element, "detalle": detail})

    for claim in claims:
        name = _short(claim["statement"])
        links = links_by_claim.get(claim["claim_id"], [])
        support = [e for e in links if e["relation"] == SUPPORT]
        against = [e for e in links if e["relation"] == CONTRADICT]
        status, confidence = claim["status"], claim["confidence"]
        if not links:
            add("revisar" if status in ("A", "B") else "info", "AFIRMACION_SIN_EVIDENCIA", name,
                f"Clasificada «{status}» sin ninguna evidencia vinculada.")
        if status in ("A", "B") and links and not support:
            add("revisar", "SIN_EVIDENCIA_QUE_APOYE", name,
                f"Clasificada «{status}» pero ninguna evidencia vinculada tiene la relación «apoya».")
        if status == "B" or confidence == "ALTA":
            groups = {_group_key(e, sources, artifacts) for e in support}
            if support and len(groups) < 2:
                add("revisar", "CORROBORACION_NO_INDEPENDIENTE", name,
                    f"Clasificación «{status}» / confianza «{confidence}» con evidencia que apoya de {len(groups)} origen(es) registrado(s). "
                    "Solo se ve lo registrado (grupo de dependencia de la fuente); no prueba independencia real ni su ausencia.")
        if support and against:
            add("revisar", "EVIDENCIA_EN_CONFLICTO", name,
                f"Hay {len(support)} evidencia(s) que apoya(n) y {len(against)} que contradice(n). La aplicación no decide cuál pesa más: compara los localizadores.")
        if status in ("A", "B") and against:
            add("revisar", "CLASIFICACION_CON_EVIDENCIA_CONTRARIA", name,
                f"Clasificada «{status}» con {len(against)} evidencia(s) registrada(s) en contra.")
        if status == "F" and not against:
            add("revisar", "CONTRADICHO_SIN_EVIDENCIA_CONTRARIA", name,
                "Clasificada «F» (contradicho) sin evidencia con la relación «contradice».")
        if confidence == "ALTA" and not str(claim.get("justification") or "").strip():
            add("revisar", "CONFIANZA_ALTA_SIN_JUSTIFICACION", name, "Confianza «ALTA» sin justificación escrita.")
        rows = ach_by_claim.get(claim["claim_id"], [])
        if rows:
            distinct = {r["hypothesis_id"] for r in rows}
            if len(distinct) < 2:
                add("revisar", "UNA_SOLA_HIPOTESIS_EN_ACH", name, "La matriz ACH solo cubre una hipótesis; compara al menos dos explicaciones rivales.")
            if all(r["assessment"] in NON_DISCRIMINATING for r in rows):
                add("revisar", "SIN_EVIDENCIA_DISCRIMINANTE", name, "Ninguna fila ACH es «consistente» o «inconsistente»: nada distingue entre las hipótesis todavía.")
            missing_change = sum(1 for r in rows if not str(r.get("what_changes") or "").strip())
            if missing_change:
                add("info", "ACH_SIN_QUE_CAMBIARIA", name, f"{missing_change} fila(s) ACH sin «qué evidencia podría cambiar la evaluación».")

    in_ach = {r["hypothesis_id"] for r in ach_rows}
    for hypothesis in hypotheses:
        if hypothesis["hypothesis_id"] not in in_ach:
            add("info", "HIPOTESIS_SIN_FILAS_ACH", _short(hypothesis["label"]), "Hipótesis registrada sin ninguna fila en la matriz ACH.")

    linked_artifacts = {e["artifact_id"] for e in evidence if e.get("artifact_id")}
    unlinked = [a["original_name"] for a in artifacts_list if a["artifact_id"] not in linked_artifacts]
    if unlinked:
        shown = ", ".join(unlinked[:8]) + (" …" if len(unlinked) > 8 else "")
        add("info", "ARCHIVO_SIN_VINCULAR", f"{len(unlinked)} archivo(s)", f"Ninguna afirmación cita estos archivos como evidencia: {shown}.")

    for gap in store.list_gaps(project_id):
        if gap["status"] == "pendiente":
            add("info", "DATOS_PENDIENTES", _short(gap["question"]), "Dato faltante registrado y todavía pendiente.")

    found.sort(key=lambda item: 0 if item["nivel"] == "revisar" else 1)
    return found
