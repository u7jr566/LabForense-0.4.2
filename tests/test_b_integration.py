"""Pruebas de la 0.4.2 sobre uso junto con otra carpeta de datos (B / 0.3) y sobre la lectura exacta de resultados JSON."""
from __future__ import annotations
import hashlib, json, sqlite3
import pytest
from app.cli import main as cli_main
from app.documents import DocumentError, extract_text
from app.store import LabError, Store
from app.tabular import load_table, read_json


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _database_like_03(path) -> None:
    """Esquema como el de LabForense 0.3 (la base de B): sin la tabla schema_meta de 0.4."""
    con = sqlite3.connect(path)
    con.executescript("""PRAGMA user_version=2;
        CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE files(id TEXT PRIMARY KEY, project_id TEXT, sha256 TEXT);
        CREATE TABLE activity_log(sequence INTEGER PRIMARY KEY, project_id TEXT, action TEXT);
        INSERT INTO projects VALUES('p1','caso');""")
    con.commit(); con.close()


def _tables(path) -> list[str]:
    con = sqlite3.connect(path)
    try: return sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    finally: con.close()


def test_foreign_database_is_refused_and_left_untouched(tmp_path):
    root = tmp_path / "datos"; root.mkdir(); db = root / "labforense.sqlite3"; _database_like_03(db)
    before, listing = _sha(db), sorted(p.name for p in root.iterdir())
    with pytest.raises(LabError, match="no creó"):
        Store(root)
    assert _sha(db) == before                                   # ni un byte de la base ajena cambió
    assert sorted(p.name for p in root.iterdir()) == listing    # no se crearon carpetas projects/, backups/, imports/
    assert _tables(db) == ["activity_log", "files", "projects"]  # no se añadieron las 11 tablas de 0.4


def test_file_that_is_not_sqlite_is_refused_and_left_untouched(tmp_path):
    db = tmp_path / "labforense.sqlite3"; db.write_bytes(b"esto no es una base de datos " * 80)
    before = _sha(db)
    with pytest.raises(LabError, match="no se puede leer"):
        Store(tmp_path)
    assert _sha(db) == before and not (tmp_path / "projects").exists()


def test_zero_byte_file_is_initialized_as_a_new_database(tmp_path):
    (tmp_path / "labforense.sqlite3").write_bytes(b"")
    store = Store(tmp_path)
    assert "schema_meta" in _tables(store.db_path) and store.list_projects() == []


def test_database_without_tables_is_treated_as_new(tmp_path):
    con = sqlite3.connect(tmp_path / "labforense.sqlite3"); con.execute("CREATE TABLE temporal(x)"); con.execute("DROP TABLE temporal"); con.commit(); con.close()
    store = Store(tmp_path)
    assert "schema_meta" in _tables(store.db_path)


def test_own_database_reopens_and_keeps_its_data(tmp_path):
    first = Store(tmp_path); pid = first.create_project("Caso")
    again = Store(tmp_path)
    assert [p["project_id"] for p in again.list_projects()] == [pid]


def test_cli_reports_the_refusal_without_touching_the_foreign_database(tmp_path, capsys):
    root = tmp_path / "datos"; root.mkdir(); db = root / "labforense.sqlite3"; _database_like_03(db); before = _sha(db)
    code = cli_main(["verify", "--data-dir", str(root)])
    assert code != 0 and "no creó" in capsys.readouterr().err
    assert _sha(db) == before


def test_json_result_exported_by_b_keeps_every_digit(tmp_path):
    raw = {"columnas": ["categoria", "registros", "total"], "filas": [["Obras", "2", "0.30"], ["Servicios", "4", "10000000000000001.30"]]}
    store = Store(tmp_path / "datos"); pid = store.create_project("B")
    artifact = store.ingest_bytes(pid, "resultado_B.json", json.dumps(raw).encode())
    table = load_table(store.resolve_artifact(artifact), ".json")
    assert table.columns == ["categoria", "registros", "total"]
    assert table.rows == [["Obras", "2", "0.30"], ["Servicios", "4", "10000000000000001.30"]]


def test_json_numbers_are_not_rounded_through_float(tmp_path):
    path = tmp_path / "numeros.json"
    path.write_text('[{"id":"a","total":10000000000000001.30,"pct":0.30,"big":12345678901234567890123,"v":[0.30,1,{"k":2.50}]}]', encoding="utf-8")
    table = read_json(path)
    assert table.rows == [["a", "10000000000000001.30", "0.30", "12345678901234567890123", '[0.30,1,{"k":2.50}]']]


def test_json_with_irregular_filas_uses_the_general_reader(tmp_path):
    path = tmp_path / "irregular.json"
    path.write_text('{"columnas":["a","b"],"filas":[[1],[2,3]]}', encoding="utf-8")
    table = read_json(path)
    assert table.columns == ["columnas", "filas"] and len(table.rows) == 1


def test_json_events_list_becomes_one_row_per_event(tmp_path):
    path = tmp_path / "bitacora.json"
    path.write_text(json.dumps({"formato": "labforense/bitacora/1", "eventos": [{"sequence": 1, "action": "A"}, {"sequence": 2, "action": "B"}]}), encoding="utf-8")
    table = read_json(path)
    assert table.columns == ["sequence", "action"] and table.rows == [["1", "A"], ["2", "B"]]


@pytest.mark.parametrize("name,payload", [
    ("subtitulos.srt", "1\n00:00:01,000 --> 00:00:03,500\nBuenos días, señor juez.\n".encode("utf-8")),
    ("subtitulos.vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:03.500\nBuenos días, señor juez.\n".encode("utf-8")),
])
def test_subtitle_files_are_accepted_and_extracted_without_changes(tmp_path, name, payload):
    store = Store(tmp_path / "datos"); pid = store.create_project("Video")
    artifact = store.ingest_bytes(pid, name, payload)
    result = extract_text(store, artifact["artifact_id"])
    assert result["text"] == payload.decode("utf-8") and result["warnings"] == []
    assert store.verify_artifact(artifact["artifact_id"])["status"] == "CORRECTO"


def test_text_file_not_in_utf8_gives_a_clear_error_and_keeps_the_original(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Windows")
    artifact = store.ingest_bytes(pid, "nota.txt", "Señor juez".encode("cp1252"))
    with pytest.raises(DocumentError, match="UTF-8"):
        extract_text(store, artifact["artifact_id"])
    assert store.verify_artifact(artifact["artifact_id"])["status"] == "CORRECTO"


def _ingest_event(store, artifact_id) -> dict:
    """Detalle (ya decodificado) del evento ARTIFACT_INGESTED de ese archivo."""
    for event in store.events():
        if event["action"] == "ARTIFACT_INGESTED":
            details = json.loads(event["details_json"])
            if details["artifact_id"] == artifact_id:
                return details
    raise AssertionError("no hay evento ARTIFACT_INGESTED para el archivo")


def test_original_file_name_is_kept_when_the_stored_name_is_sanitized(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Video")
    artifact = store.ingest_bytes(pid, "Transcripción video Tandazo (min 1-38).txt", "Buenos días.".encode("utf-8"))
    assert artifact["original_name"] == "Transcripci_n_video_Tandazo_min_1-38_.txt"           # nombre ya saneado, como en 0.4.1 (varios símbolos seguidos pasan a un solo "_")
    metadata = json.loads(artifact["metadata_json"])
    assert metadata["filename_as_uploaded"] == "Transcripción video Tandazo (min 1-38).txt"   # nombre tal como llegó
    assert _ingest_event(store, artifact["artifact_id"])["filename_as_uploaded"] == "Transcripción video Tandazo (min 1-38).txt"


def test_plain_file_name_adds_no_extra_field(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Simple")
    artifact = store.ingest_bytes(pid, "nota.txt", b"hola")
    assert artifact["original_name"] == "nota.txt" and "filename_as_uploaded" not in json.loads(artifact["metadata_json"])
    assert "filename_as_uploaded" not in _ingest_event(store, artifact["artifact_id"])


def test_path_components_in_the_uploaded_name_are_dropped(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Ruta")
    artifact = store.ingest_bytes(pid, "../../etc/Declaración final.txt", b"texto")
    assert "/" not in json.loads(artifact["metadata_json"])["filename_as_uploaded"]
    assert json.loads(artifact["metadata_json"])["filename_as_uploaded"] == "Declaración final.txt"
    assert (store.root / artifact["rel_path"]).parent.name == "originals"          # nada se escribió fuera de la carpeta del proyecto


def test_caller_metadata_wins_over_the_recorded_name(tmp_path):
    store = Store(tmp_path / "datos"); pid = store.create_project("Meta")
    artifact = store.ingest_bytes(pid, "Acta única.txt", b"acta", metadata={"filename_as_uploaded": "fijado por quien llama", "nota": "x"})
    metadata = json.loads(artifact["metadata_json"])
    assert metadata["filename_as_uploaded"] == "fijado por quien llama" and metadata["nota"] == "x"
