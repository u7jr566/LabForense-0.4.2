"""Pruebas de interfaz de la 0.4.2 con el motor de pruebas de Streamlit (AppTest). No abren un navegador."""
from __future__ import annotations
import hashlib, sqlite3
from pathlib import Path
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest
from app.documents import extract_text
from app.store import Store

ROOT = Path(__file__).resolve().parents[1]
LINES = [f"{n}.{m} El Comité examinó el alegato número {n}.{m} del autor." for n in range(1, 6) for m in range(1, 21)]
LINES[57] = "10.18 El Comité considera que la supresión de la pensión constituyó una pena en el sentido del artículo 15.1."


def _start(monkeypatch, data: Path) -> AppTest:
    monkeypatch.setenv("LABFORENSE_DATA", str(data))
    app = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=90)
    app.run()
    return app


def _shown_text(app: AppTest) -> str:
    return "\n".join(str(getattr(e, "value", "")) for kind in ("code", "markdown", "caption", "warning", "success", "info", "error") for e in getattr(app, kind))


def _store_with_document(tmp_path):
    data = tmp_path / "datos"; store = Store(data); pid = store.create_project("Caso lector")
    aid = store.ingest_bytes(pid, "dictamen.txt", "\n\n".join(LINES).encode("utf-8"))["artifact_id"]
    claim = store.add_claim(pid, "El Comité declaró retroactiva la supresión de la pensión", status="B", confidence="MEDIA", justification="párrafo 10.18")
    return data, store, pid, aid, claim


def test_reader_shows_numbered_text_searches_cites_and_links_evidence(tmp_path, monkeypatch):
    data, store, pid, aid, claim = _store_with_document(tmp_path)
    app = _start(monkeypatch, data)
    assert not app.exception
    assert "Todavía no hay texto extraído" in _shown_text(app)
    app = next(b for b in app.button if b.label == "Extraer texto / actualizar extracción").click().run()
    assert not app.exception and "supresión de la pensión" not in _shown_text(app)  # solo se ven las primeras líneas
    views = [c.value for c in app.code if " | " in c.value.splitlines()[0]]
    assert views and views[0].splitlines()[0].startswith(" 1 | 1.1 El Comité") and len(views[0].splitlines()) == 80
    assert any(e.type == "download_button" for e in app.get("download_button"))

    app.text_input(key=f"rd_q_{aid}").set_value("supresion de la pension").run()  # sin tildes: la búsqueda exacta no halla nada y lo dice
    shown = _shown_text(app)
    assert "Sin coincidencias exactas" in shown and "1 coincidencia(s) en 1 línea(s)" in shown and "distingue tildes" in shown
    assert not [df for df in app.dataframe if "línea" in list(df.value.columns)]
    app.text_input(key=f"rd_q_{aid}").set_value("supresión de la pensión").run()
    table = next(df.value for df in app.dataframe if "línea" in list(df.value.columns))
    assert table.to_dict("records")[0]["línea"] == 115
    jump = app.selectbox(key=f"rd_jump_{aid}"); jump.select(int(jump.options[1].split()[-1])).run()
    centered = next(c.value for c in app.code if " | " in c.value.splitlines()[0])
    assert centered.splitlines()[0].startswith("112 | ") and "10.18 El Comité considera" in centered

    app.number_input(key=f"rd_cs_{aid}").set_value(115).run(); app.number_input(key=f"rd_ce_{aid}").set_value(115).run()
    citation = next(c.value for c in app.code if c.value.startswith("«"))
    derived_sha = hashlib.sha256(("\n\n".join(LINES)).encode("utf-8")).hexdigest()
    assert "«10.18 El Comité considera" in citation and "línea 115" in citation and derived_sha in citation

    app = next(b for b in app.button if b.label == "Vincular este fragmento como evidencia").click().run()
    assert not app.exception and "Evidencia vinculada" in _shown_text(app)
    link = Store(data).list_claim_evidence(pid)[0]
    assert link["claim_id"] == claim and link["artifact_id"] == aid and link["relation"] == "apoya"
    assert link["locator"].startswith("Texto derivado, línea 115 [derivado SHA-256 " + derived_sha[:16]) and "10.18 El Comité considera" in link["note"]

    app.number_input(key=f"rd_start_{aid}").set_value(1).run()
    app.button(key=f"rd_next_{aid}").click().run()
    assert app.number_input(key=f"rd_start_{aid}").value == 81


def test_reader_refuses_a_derived_text_that_was_changed_by_hand(tmp_path, monkeypatch):
    data, store, pid, aid, claim = _store_with_document(tmp_path)
    extract_text(store, aid)
    with store.connect() as c:
        rel = c.execute("SELECT rel_path FROM document_text WHERE artifact_id=?", (aid,)).fetchone()[0]
    (store.root / rel).write_text("texto alterado a mano", encoding="utf-8")
    app = _start(monkeypatch, data)
    assert not app.exception and "El texto derivado cambió" in _shown_text(app)
    assert not any(c.value.startswith(" 1 | ") for c in app.code)


def test_foreign_database_gives_a_message_not_a_traceback_and_stays_untouched(tmp_path, monkeypatch):
    data = tmp_path / "datos"; data.mkdir(); db = data / "labforense.sqlite3"
    con = sqlite3.connect(db); con.executescript("CREATE TABLE projects(id TEXT); CREATE TABLE activity_log(sequence INTEGER);"); con.commit(); con.close()
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    app = _start(monkeypatch, data)
    assert not app.exception and any("no creó" in e.value for e in app.error)
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_integrity_tab_says_hash_matches_and_what_that_does_not_prove(tmp_path, monkeypatch):
    data, store, pid, aid, claim = _store_with_document(tmp_path)
    app = _start(monkeypatch, data)
    cells = [str(v) for df in app.dataframe for v in df.value.to_numpy().ravel()]
    assert "HASH COINCIDENTE" in cells and "CORRECTO" not in cells
    assert "No acredita autenticidad, autoría, veracidad ni validez jurídica" in _shown_text(app)


def test_ach_tab_shows_claim_matrix_and_gap_review(tmp_path, monkeypatch):
    data, store, pid, aid, claim = _store_with_document(tmp_path)
    store.add_claim(pid, "Hecho sin nada que lo respalde", status="A", confidence="ALTA")
    app = _start(monkeypatch, data)
    assert not app.exception
    frames = [df.value for df in app.dataframe]
    assert any("evidencia que apoya" in list(f.columns) for f in frames)
    review = next(f for f in frames if "codigo" in list(f.columns))
    assert "AFIRMACION_SIN_EVIDENCIA" in set(review["codigo"]) and "CONFIANZA_ALTA_SIN_JUSTIFICACION" in set(review["codigo"])
    assert "no lee las fuentes" in _shown_text(app)
