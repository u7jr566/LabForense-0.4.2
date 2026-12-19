from __future__ import annotations
import json, os, re, shutil, sqlite3, tempfile, uuid, zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from .utils import ZERO_HASH, canonical_json, safe_filename, safe_relative_path, sha256_bytes, sha256_file, utc_now

APP_VERSION = "0.4.2"

def _package_version(name: str) -> str:
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return "not-installed-or-unknown"

MAX_FILE_BYTES = 20 * 1024 * 1024

class LabError(Exception):
    """Error controlado que puede mostrarse al usuario."""

class DuplicateArtifactError(LabError):
    pass

class Store:
    def __init__(self, data_dir: str | Path):
        self.root = Path(data_dir).expanduser().resolve()
        self.db_path = self.root / "labforense.sqlite3"
        self.projects_dir = self.root / "projects"
        self._refuse_foreign_database()
        self.root.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _refuse_foreign_database(self) -> None:
        """No abrir ni modificar una base SQLite que esta aplicación no creó.

        Antes de 0.4.2, apuntar LABFORENSE_DATA a la carpeta de otra versión (por ejemplo la 0.3) añadía
        11 tablas y 4 índices a esa base sin avisar. La comprobación es de solo lectura. Un archivo vacío o
        una base sin tablas se tratan como nuevos; una base propia siempre tiene la tabla ``schema_meta``.
        """
        try:
            if not self.db_path.is_file() or self.db_path.stat().st_size == 0:
                return
        except OSError:
            return
        try:
            probe = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True, timeout=20)
            try:
                tables = {row[0] for row in probe.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            finally:
                probe.close()
        except sqlite3.OperationalError:
            return  # No concluyente (bloqueo, diario sin recuperar): se mantiene el comportamiento anterior.
        except sqlite3.DatabaseError as exc:
            raise LabError("En la carpeta de datos hay un archivo labforense.sqlite3 que no se puede leer como base SQLite. "
                           "No se abre ni se modifica. Usa una carpeta vacía o define LABFORENSE_DATA con otra ruta.") from exc
        if tables and "schema_meta" not in tables:
            raise LabError("La carpeta de datos ya contiene una base labforense.sqlite3 que LabForense 0.4 no creó "
                           "(por ejemplo, la de la versión 0.3 u otra aplicación). No se abre ni se modifica. "
                           "Usa una carpeta vacía o define LABFORENSE_DATA con otra ruta; para traer proyectos de la 0.3 "
                           "usa «python -m app.cli migrate-03».")

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    @contextmanager
    def transaction(self):
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS schema_meta(version INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS projects(
                project_id TEXT PRIMARY KEY, name TEXT NOT NULL, objective TEXT DEFAULT '',
                discipline TEXT DEFAULT 'General', jurisdiction TEXT DEFAULT '', period TEXT DEFAULT '',
                questions TEXT DEFAULT '[]', description TEXT DEFAULT '', status TEXT DEFAULT 'active',
                notes TEXT DEFAULT '', created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS artifacts(
                artifact_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                original_name TEXT NOT NULL, rel_path TEXT NOT NULL, extension TEXT NOT NULL,
                media_type TEXT DEFAULT '', size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
                ingested_at_utc TEXT NOT NULL, source_id TEXT, metadata_json TEXT DEFAULT '{}',
                UNIQUE(project_id, sha256));
            CREATE TABLE IF NOT EXISTS sources(
                source_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                title TEXT NOT NULL, institution TEXT DEFAULT '', author TEXT DEFAULT '', url_original TEXT DEFAULT '',
                url_final TEXT DEFAULT '', published_date TEXT DEFAULT '', consulted_date TEXT DEFAULT '',
                coverage TEXT DEFAULT '', license TEXT DEFAULT '', format TEXT DEFAULT '', acquisition_method TEXT DEFAULT '',
                artifact_id TEXT, dependency_group TEXT DEFAULT '', limitations TEXT DEFAULT '', notes TEXT DEFAULT '',
                created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS claims(
                claim_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                statement TEXT NOT NULL, scope TEXT DEFAULT '', status TEXT DEFAULT 'E',
                confidence TEXT DEFAULT 'INSUFICIENTE', justification TEXT DEFAULT '',
                created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS hypotheses(
                hypothesis_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                label TEXT NOT NULL, description TEXT DEFAULT '', created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS claim_evidence(
                link_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES claims(claim_id),
                artifact_id TEXT, source_id TEXT, locator TEXT DEFAULT '', relation TEXT DEFAULT 'contexto',
                note TEXT DEFAULT '', created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ach_rows(
                ach_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES claims(claim_id),
                hypothesis_id TEXT NOT NULL REFERENCES hypotheses(hypothesis_id),
                evidence_label TEXT NOT NULL, assessment TEXT NOT NULL, explanation TEXT DEFAULT '',
                what_changes TEXT DEFAULT '', created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS missing_data(
                gap_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                question TEXT NOT NULL, why_needed TEXT DEFAULT '', suggested_source TEXT DEFAULT '',
                status TEXT DEFAULT 'pendiente', result_note TEXT DEFAULT '', created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(
                run_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                kind TEXT NOT NULL, title TEXT NOT NULL, input_json TEXT NOT NULL, result_json TEXT NOT NULL,
                manifest_json TEXT NOT NULL, created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS document_text(
                artifact_id TEXT PRIMARY KEY REFERENCES artifacts(artifact_id), rel_path TEXT NOT NULL,
                pages INTEGER DEFAULT 0, extracted_at_utc TEXT NOT NULL, sha256 TEXT NOT NULL, status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS outputs(
                output_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                run_id TEXT REFERENCES runs(run_id), rel_path TEXT NOT NULL, filename TEXT NOT NULL,
                kind TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS activity_log(
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT REFERENCES projects(project_id),
                action TEXT NOT NULL, details_json TEXT NOT NULL, timestamp_utc TEXT NOT NULL,
                previous_hash TEXT NOT NULL, event_hash TEXT NOT NULL UNIQUE);
            CREATE INDEX IF NOT EXISTS idx_artifacts_project ON artifacts(project_id);
            CREATE INDEX IF NOT EXISTS idx_sources_project ON sources(project_id);
            CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id);
            CREATE INDEX IF NOT EXISTS idx_activity_project ON activity_log(project_id, sequence);
            """)
            row = c.execute("SELECT COUNT(*) FROM schema_meta").fetchone()[0]
            if not row:
                c.execute("INSERT INTO schema_meta(version) VALUES (1)")
        self._ensure_global_directories()

    def _ensure_global_directories(self):
        for name in ("backups", "imports"):
            (self.root / name).mkdir(exist_ok=True)

    def _project_dir(self, project_id: str) -> Path:
        if not project_id or any(ch not in "0123456789abcdef-" for ch in project_id.lower()):
            raise LabError("Identificador de investigación inválido.")
        p = (self.projects_dir / project_id).resolve()
        if self.projects_dir.resolve() not in p.parents:
            raise LabError("La ruta de investigación sale del almacén.")
        return p

    def _log(self, c: sqlite3.Connection, project_id: str | None, action: str, details: dict[str, Any]):
        last = c.execute("SELECT sequence,event_hash FROM activity_log ORDER BY sequence DESC LIMIT 1").fetchone()
        seq = (last["sequence"] if last else 0) + 1
        prev = last["event_hash"] if last else ZERO_HASH
        timestamp = utc_now()
        payload={"operator_label":os.environ.get("LABFORENSE_OPERATOR", "no declarado"),"clock_status":"unknown",**details}
        details_json = canonical_json(payload)
        event_hash = sha256_bytes(canonical_json([seq, project_id, action, details_json, timestamp, prev]).encode("utf-8"))
        c.execute("INSERT INTO activity_log(sequence,project_id,action,details_json,timestamp_utc,previous_hash,event_hash) VALUES (?,?,?,?,?,?,?)",
                  (seq, project_id, action, details_json, timestamp, prev, event_hash))

    def create_project(self, name: str, objective: str = "", discipline: str = "General", jurisdiction: str = "",
                       period: str = "", description: str = "", questions: list[str] | None = None, notes: str = "") -> str:
        name = name.strip()
        if not name or len(name) > 120:
            raise LabError("El nombre debe tener entre 1 y 120 caracteres.")
        pid = uuid.uuid4().hex
        now = utc_now()
        pdir = self._project_dir(pid)
        for folder in ("originals", "derived", "reports", "runs"):
            (pdir / folder).mkdir(parents=True, exist_ok=True)
        try:
            with self.transaction() as c:
                c.execute("INSERT INTO projects(project_id,name,objective,discipline,jurisdiction,period,questions,description,status,notes,created_at_utc,updated_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (pid,name,objective,discipline,jurisdiction,period,json.dumps(questions or [],ensure_ascii=False),description,"active",notes,now,now))
                self._log(c,pid,"PROJECT_CREATED",{"name":name,"discipline":discipline})
        except Exception:
            shutil.rmtree(pdir, ignore_errors=True)
            raise
        return pid

    def update_project(self, project_id: str, **fields):
        allowed = {"name","objective","discipline","jurisdiction","period","description","status","notes","questions"}
        updates = {k:v for k,v in fields.items() if k in allowed}
        if not updates:
            return
        if "status" in updates and updates["status"] not in ("active","archived"):
            raise LabError("Estado de investigación no válido.")
        if "questions" in updates:
            updates["questions"] = json.dumps(updates["questions"],ensure_ascii=False)
        if "name" in updates and (not str(updates["name"]).strip() or len(str(updates["name"]))>120):
            raise LabError("Nombre de investigación no válido.")
        updates["updated_at_utc"] = utc_now()
        sql = ",".join(f"{k}=?" for k in updates)
        with self.transaction() as c:
            cur=c.execute(f"UPDATE projects SET {sql} WHERE project_id=?", (*updates.values(),project_id))
            if cur.rowcount == 0:
                raise LabError("Investigación no encontrada.")
            self._log(c,project_id,"PROJECT_UPDATED",{k:v for k,v in fields.items() if k in allowed})

    def list_projects(self, include_archived: bool = True) -> list[dict]:
        q = "SELECT * FROM projects" + ("" if include_archived else " WHERE status='active'") + " ORDER BY created_at_utc DESC"
        with self.connect() as c:
            rows = c.execute(q).fetchall()
        out=[]
        for r in rows:
            d=dict(r)
            try: d["questions"] = json.loads(d["questions"] or "[]")
            except json.JSONDecodeError: d["questions"]=[]
            out.append(d)
        return out

    def get_project(self, project_id: str) -> dict:
        with self.connect() as c:
            r=c.execute("SELECT * FROM projects WHERE project_id=?",(project_id,)).fetchone()
        if not r: raise LabError("Investigación no encontrada.")
        d=dict(r); d["questions"]=json.loads(d["questions"] or "[]"); return d

    def add_source(self, project_id: str, title: str, institution: str = "", author: str = "", url_original: str = "",
                   url_final: str = "", published_date: str = "", consulted_date: str = "", coverage: str = "",
                   license: str = "", format: str = "", acquisition_method: str = "manual", dependency_group: str = "",
                   limitations: str = "", notes: str = "", artifact_id: str | None = None) -> str:
        if not title.strip(): raise LabError("La fuente necesita un título.")
        sid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            if artifact_id:
                owner=c.execute("SELECT project_id FROM artifacts WHERE artifact_id=?",(artifact_id,)).fetchone()
                if not owner or owner["project_id"]!=project_id: raise LabError("El archivo asociado no pertenece a esta investigación.")
            c.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (sid,project_id,title.strip(),institution,author,url_original,url_final,published_date,consulted_date,coverage,license,format,acquisition_method,artifact_id,dependency_group,limitations,notes,now))
            self._log(c,project_id,"SOURCE_ADDED",{"source_id":sid,"title":title,"url":url_original})
        return sid

    def list_sources(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM sources WHERE project_id=? ORDER BY created_at_utc DESC",(project_id,)).fetchall()]

    def add_gap(self, project_id: str, question: str, why_needed: str = "", suggested_source: str = "") -> str:
        if not question.strip(): raise LabError("Describe el dato faltante o la pregunta pendiente.")
        gid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            c.execute("INSERT INTO missing_data VALUES (?,?,?,?,?,?,?,?,?)",(gid,project_id,question,why_needed,suggested_source,"pendiente","",now,now))
            self._log(c,project_id,"DATA_GAP_ADDED",{"gap_id":gid,"question":question})
        return gid

    def update_gap(self, gap_id: str, status: str, result_note: str = ""):
        if status not in ("pendiente","consultado","resuelto","no_disponible"): raise LabError("Estado de vacío no válido.")
        with self.transaction() as c:
            row=c.execute("SELECT project_id FROM missing_data WHERE gap_id=?",(gap_id,)).fetchone()
            if not row: raise LabError("Vacío de información no encontrado.")
            c.execute("UPDATE missing_data SET status=?,result_note=?,updated_at_utc=? WHERE gap_id=?",(status,result_note,utc_now(),gap_id))
            self._log(c,row["project_id"],"DATA_GAP_UPDATED",{"gap_id":gap_id,"status":status})

    def list_gaps(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM missing_data WHERE project_id=? ORDER BY status,created_at_utc",(project_id,)).fetchall()]

    def ingest_bytes(self, project_id: str, filename: str, data: bytes, metadata: dict | None = None) -> dict:
        if not data: raise LabError("El archivo está vacío.")
        if len(data)>MAX_FILE_BYTES: raise LabError(f"El archivo supera el límite de {MAX_FILE_BYTES//(1024*1024)} MB.")
        digest=sha256_bytes(data); aid=uuid.uuid4().hex
        original_name=safe_filename(filename); ext=Path(original_name).suffix.lower()
        uploaded_as=Path(str(filename or "")).name[:255]  # safe_filename sustituye tildes, espacios y paréntesis: se conserva el nombre tal como llegó
        if uploaded_as and uploaded_as!=original_name: metadata={"filename_as_uploaded":uploaded_as,**(metadata or {})}
        allowed={".csv",".xlsx",".json",".parquet",".pdf",".txt",".srt",".vtt",".docx"}
        if ext not in allowed: raise LabError(f"Formato no admitido: {ext or 'sin extensión'}. Admite CSV, XLSX, JSON, Parquet, PDF, TXT, SRT, VTT y DOCX.")
        pdir=self._project_dir(project_id); rel=Path("projects")/project_id/"originals"/f"{aid}{ext}"
        raw_dest=self.root/rel
        cursor=self.root
        for part in rel.parts:
            cursor=cursor/part
            if cursor.is_symlink(): raise LabError("La ruta de almacenamiento contiene un enlace simbólico.")
        dest=raw_dest.resolve(strict=False)
        if self.root not in dest.parents or dest==self.root: raise LabError("Ruta de almacenamiento no permitida.")
        with self.connect() as c:
            if c.execute("SELECT 1 FROM artifacts WHERE project_id=? AND sha256=?",(project_id,digest)).fetchone():
                raise DuplicateArtifactError("Este contenido ya está registrado en la investigación.")
        tmp=dest.with_suffix(dest.suffix+".part")
        tmp.write_bytes(data); os.replace(tmp,dest)
        try: dest.chmod(0o444)
        except OSError: pass
        now=utc_now(); media=(metadata or {}).get("media_type","")
        try:
            with self.transaction() as c:
                source_id=(metadata or {}).get("source_id")
                if source_id:
                    source=c.execute("SELECT project_id FROM sources WHERE source_id=?",(source_id,)).fetchone()
                    if not source or source["project_id"]!=project_id: raise LabError("La fuente asociada no pertenece a esta investigación.")
                c.execute("INSERT INTO artifacts(artifact_id,project_id,original_name,rel_path,extension,media_type,size_bytes,sha256,ingested_at_utc,source_id,metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (aid,project_id,original_name,rel.as_posix(),ext,media,len(data),digest,now,source_id,canonical_json(metadata or {})))
                details={"artifact_id":aid,"filename":original_name,"sha256":digest,"bytes":len(data)}
                if (metadata or {}).get("filename_as_uploaded"): details["filename_as_uploaded"]=metadata["filename_as_uploaded"]
                self._log(c,project_id,"ARTIFACT_INGESTED",details)
        except Exception:
            try: dest.chmod(0o600); dest.unlink(missing_ok=True)
            except OSError: pass
            raise
        return self.get_artifact(aid)

    def get_artifact(self, artifact_id: str) -> dict:
        with self.connect() as c: r=c.execute("SELECT * FROM artifacts WHERE artifact_id=?",(artifact_id,)).fetchone()
        if not r: raise LabError("Archivo no encontrado.")
        return dict(r)

    def list_artifacts(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM artifacts WHERE project_id=? ORDER BY ingested_at_utc DESC",(project_id,)).fetchall()]

    def resolve_artifact(self, artifact: dict) -> Path:
        rel=safe_relative_path(artifact["rel_path"])
        candidate=self.root/rel
        # Reject every symlink in the path; don't follow one even if it currently points inside.
        cursor=self.root
        for part in rel.parts:
            cursor=cursor/part
            if cursor.is_symlink(): raise LabError("La ruta contiene un enlace simbólico; acceso bloqueado.")
        resolved=candidate.resolve(strict=False)
        if self.root not in resolved.parents or resolved==self.root: raise LabError("La ruta sale del almacén de datos.")
        return resolved

    def verify_artifact(self, artifact_id: str) -> dict:
        a=self.get_artifact(artifact_id)
        try:
            p=self.resolve_artifact(a)
        except (LabError,ValueError,OSError) as exc:
            return {"status":"RUTA_BLOQUEADA","expected":a["sha256"],"actual":None,"message":str(exc)}
        if not p.is_file(): return {"status":"FALTA","expected":a["sha256"],"actual":None}
        actual=sha256_file(p)
        return {"status":"CORRECTO" if actual==a["sha256"] else "MODIFICADO","expected":a["sha256"],"actual":actual}

    def record_run(self, project_id: str, kind: str, title: str, inputs: dict, result: dict, manifest: dict | None = None, run_id: str | None = None) -> str:
        rid=run_id or uuid.uuid4().hex
        if not isinstance(rid,str) or not re.fullmatch(r"[0-9a-f]{32}",rid):
            raise LabError("Identificador de ejecución no válido.")
        now=utc_now()
        result_bytes=(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True,default=str,allow_nan=False)+"\n").encode("utf-8")
        run_dir=self._project_dir(project_id)/"runs"; run_dir.mkdir(parents=True,exist_ok=True)
        manifest_path=run_dir/f"{rid}_manifest.json"; result_path=run_dir/f"{rid}_result.json"
        result_path_rel=result_path.relative_to(self.root).as_posix()
        result_digest=sha256_bytes(result_bytes)
        man={**(manifest or {}),
             "schema":"labforense/run/1","run_id":rid,"created_at_utc":now,"application_version":APP_VERSION,
             "project_id":project_id,"kind":kind,"title":title,"inputs":inputs,
             "algorithm_version":f"{kind}/1", "operator_label":os.environ.get("LABFORENSE_OPERATOR", "no declarado"),
             "clock_status":"unknown", "source_commit":os.environ.get("GIT_COMMIT", "not-recorded"),
             "environment":{"python":__import__("platform").python_version(),"platform":__import__("platform").platform(),"sqlite":sqlite3.sqlite_version,
                            "duckdb":_package_version("duckdb"),"streamlit":_package_version("streamlit"),"pyarrow":_package_version("pyarrow")},
             "result":{"relative_path":result_path_rel,"sha256":result_digest,"size_bytes":len(result_bytes)},
             "limitations":(manifest or {}).get("limitations",[])}
        manifest_bytes=(json.dumps(man,ensure_ascii=False,indent=2,sort_keys=True,default=str,allow_nan=False)+"\n").encode("utf-8")
        manifest_path.write_bytes(manifest_bytes); result_path.write_bytes(result_bytes)
        try:
            with self.transaction() as c:
                c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",(rid,project_id,kind,title,canonical_json(inputs),canonical_json(result),canonical_json(man),now))
                for path,kind_name,payload in ((manifest_path,"run_manifest",manifest_bytes),(result_path,"run_result",result_bytes)):
                    oid=uuid.uuid4().hex
                    c.execute("INSERT INTO outputs VALUES (?,?,?,?,?,?,?,?,?)",(oid,project_id,rid,path.relative_to(self.root).as_posix(),path.name,kind_name,len(payload),sha256_bytes(payload),now))
                self._log(c,project_id,"RUN_RECORDED",{"run_id":rid,"kind":kind,"title":title,
                          "manifest_sha256":sha256_bytes(manifest_bytes),"result_sha256":result_digest})
        except Exception:
            manifest_path.unlink(missing_ok=True); result_path.unlink(missing_ok=True)
            raise
        return rid

    def register_output(self, project_id: str, run_id: str | None, path: str | Path, kind: str) -> str:
        raw=Path(path).expanduser()
        project_dir=self._project_dir(project_id)
        if not raw.is_absolute(): raw=raw.resolve()
        else: raw=raw
        try: raw.relative_to(project_dir)
        except ValueError: raise LabError("El derivado debe estar dentro de la carpeta de la investigación.")
        cursor=project_dir
        for part in raw.relative_to(project_dir).parts:
            cursor=cursor/part
            if cursor.is_symlink(): raise LabError("No se registran derivados que atraviesen enlaces simbólicos.")
        p=raw.resolve(strict=False)
        if project_dir not in p.parents or not p.is_file():
            raise LabError("El derivado debe ser un archivo dentro de la carpeta de la investigación.")
        oid=uuid.uuid4().hex; now=utc_now(); digest=sha256_file(p)
        with self.transaction() as c:
            if run_id and not c.execute("SELECT 1 FROM runs WHERE run_id=? AND project_id=?",(run_id,project_id)).fetchone():
                raise LabError("La ejecución asociada no pertenece a esta investigación.")
            c.execute("INSERT INTO outputs VALUES (?,?,?,?,?,?,?,?,?)",(oid,project_id,run_id,p.relative_to(self.root).as_posix(),p.name,kind,p.stat().st_size,digest,now))
            self._log(c,project_id,"OUTPUT_REGISTERED",{"output_id":oid,"run_id":run_id,"filename":p.name,"sha256":digest,"kind":kind})
        return oid

    def list_runs(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM runs WHERE project_id=? ORDER BY created_at_utc DESC",(project_id,)).fetchall()]

    def add_claim(self, project_id: str, statement: str, scope: str = "", status: str = "E", confidence: str = "INSUFICIENTE", justification: str = "") -> str:
        if not statement.strip(): raise LabError("La afirmación no puede estar vacía.")
        if status not in ("A","B","C","D","E","F"): raise LabError("Clasificación A-F no válida.")
        if confidence not in ("ALTA","MEDIA","BAJA","INSUFICIENTE"): raise LabError("Confianza declarada no válida.")
        cid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            c.execute("INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?)",(cid,project_id,statement,scope,status,confidence,justification,now,now))
            self._log(c,project_id,"CLAIM_ADDED",{"claim_id":cid,"status":status})
        return cid

    def add_hypothesis(self, project_id: str, label: str, description: str = "") -> str:
        if not label.strip(): raise LabError("La hipótesis necesita una etiqueta.")
        hid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            c.execute("INSERT INTO hypotheses VALUES (?,?,?, ?,?)",(hid,project_id,label,description,now))
            self._log(c,project_id,"HYPOTHESIS_ADDED",{"hypothesis_id":hid,"label":label})
        return hid

    def list_claims(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM claims WHERE project_id=? ORDER BY created_at_utc DESC",(project_id,)).fetchall()]

    def list_hypotheses(self, project_id: str) -> list[dict]:
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM hypotheses WHERE project_id=? ORDER BY created_at_utc",(project_id,)).fetchall()]

    def add_claim_evidence(self, claim_id: str, source_id: str | None, artifact_id: str | None, locator: str, relation: str, note: str = ""):
        if not source_id and not artifact_id: raise LabError("Vincula al menos una fuente o un archivo.")
        lid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            claim=c.execute("SELECT project_id FROM claims WHERE claim_id=?",(claim_id,)).fetchone()
            if not claim: raise LabError("Afirmación no encontrada.")
            if source_id:
                source=c.execute("SELECT project_id FROM sources WHERE source_id=?",(source_id,)).fetchone()
                if not source or source["project_id"]!=claim["project_id"]: raise LabError("La fuente no pertenece a la investigación de la afirmación.")
            if artifact_id:
                artifact=c.execute("SELECT project_id FROM artifacts WHERE artifact_id=?",(artifact_id,)).fetchone()
                if not artifact or artifact["project_id"]!=claim["project_id"]: raise LabError("El archivo no pertenece a la investigación de la afirmación.")
            c.execute("INSERT INTO claim_evidence VALUES (?,?,?,?,?,?,?,?)",(lid,claim_id,artifact_id,source_id,locator,relation,note,now))
            self._log(c,claim["project_id"],"CLAIM_EVIDENCE_LINKED",{"claim_id":claim_id,"source_id":source_id,"artifact_id":artifact_id})

    def list_claim_evidence(self, project_id: str) -> list[dict]:
        with self.connect() as c:
            rows=c.execute("SELECT ce.*,cl.statement,so.title AS source_title,a.original_name FROM claim_evidence ce JOIN claims cl ON cl.claim_id=ce.claim_id LEFT JOIN sources so ON so.source_id=ce.source_id LEFT JOIN artifacts a ON a.artifact_id=ce.artifact_id WHERE cl.project_id=? ORDER BY ce.created_at_utc DESC",(project_id,)).fetchall()
        return [dict(r) for r in rows]

    def list_ach_rows(self, project_id: str) -> list[dict]:
        with self.connect() as c:
            rows=c.execute("SELECT ar.*,cl.statement,h.label AS hypothesis_label FROM ach_rows ar JOIN claims cl ON cl.claim_id=ar.claim_id JOIN hypotheses h ON h.hypothesis_id=ar.hypothesis_id WHERE cl.project_id=? ORDER BY ar.created_at_utc DESC",(project_id,)).fetchall()
        return [dict(r) for r in rows]

    def add_ach_row(self, claim_id: str, hypothesis_id: str, evidence_label: str, assessment: str, explanation: str = "", what_changes: str = ""):
        if assessment not in ("consistente","inconsistente","no_discriminante","no_disponible"): raise LabError("Evaluación ACH no válida.")
        aid=uuid.uuid4().hex; now=utc_now()
        with self.transaction() as c:
            claim=c.execute("SELECT project_id FROM claims WHERE claim_id=?",(claim_id,)).fetchone()
            if not claim: raise LabError("Afirmación no encontrada.")
            hypothesis=c.execute("SELECT project_id FROM hypotheses WHERE hypothesis_id=?",(hypothesis_id,)).fetchone()
            if not hypothesis or hypothesis["project_id"]!=claim["project_id"]: raise LabError("La hipótesis no pertenece a la investigación de la afirmación.")
            c.execute("INSERT INTO ach_rows VALUES (?,?,?,?,?,?,?,?)",(aid,claim_id,hypothesis_id,evidence_label,assessment,explanation,what_changes,now))
            self._log(c,claim["project_id"],"ACH_ROW_ADDED",{"claim_id":claim_id,"hypothesis_id":hypothesis_id,"assessment":assessment})

    def events(self, limit: int = 500) -> list[dict]:
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM activity_log ORDER BY sequence DESC LIMIT ?",(limit,)).fetchall()][::-1]

    def verify_log(self, anchor: dict | None = None) -> dict:
        """Stream-verify the complete hash chain; an older anchor covers only its prefix."""
        import re
        anchor_seq=None; anchor_hash=None
        if anchor is not None:
            if (not isinstance(anchor,dict) or anchor.get("format")!="labforense/anchor/1" or isinstance(anchor.get("sequence"),bool)
                    or not isinstance(anchor.get("sequence"),int) or anchor.get("sequence")<0
                    or not isinstance(anchor.get("event_hash"),str)
                    or not re.fullmatch(r"[0-9a-f]{64}",anchor.get("event_hash",""))):
                return {"status":"INDETERMINADA","message":"Formato de ancla inválido o no compatible.","count":0}
            anchor_seq=anchor["sequence"]; anchor_hash=anchor["event_hash"]
        prev=ZERO_HASH; checked=0; hash_at_anchor=ZERO_HASH if anchor_seq==0 else None
        with self.connect() as c:
            cursor=c.execute("SELECT sequence,project_id,action,details_json,timestamp_utc,previous_hash,event_hash FROM activity_log ORDER BY sequence")
            for row in cursor:
                expected=checked+1
                if row["sequence"]!=expected:
                    return {"status":"INCONSISTENTE","message":f"Falta o se alteró la secuencia del evento {expected}.","count":checked}
                if row["previous_hash"]!=prev:
                    return {"status":"INCONSISTENTE","message":f"Enlace roto en evento {expected}.","count":checked}
                calc=sha256_bytes(canonical_json([row["sequence"],row["project_id"],row["action"],row["details_json"],row["timestamp_utc"],row["previous_hash"]]).encode())
                if calc!=row["event_hash"]:
                    return {"status":"INCONSISTENTE","message":f"Hash incorrecto en evento {expected}.","count":checked}
                prev=row["event_hash"]; checked+=1
                if anchor_seq==checked: hash_at_anchor=prev
        if anchor is None:
            return {"status":"VALIDA_SIN_ANCLA","message":"Cadena internamente coherente; no se puede detectar el recorte final sin ancla externa.","count":checked}
        if anchor_seq>checked or hash_at_anchor!=anchor_hash:
            return {"status":"INCONSISTENTE","message":"La cadena no alcanza o no coincide con la secuencia/hash del ancla.","count":checked,"anchor_sequence":anchor_seq}
        if anchor_seq<checked:
            return {"status":"VALIDA_CON_ANCLA_PARCIAL","message":f"El prefijo hasta el evento {anchor_seq} coincide con el ancla; hay {checked-anchor_seq} eventos posteriores todavía no cubiertos por un ancla externa.","count":checked,"anchor_sequence":anchor_seq,"unanchored_events":checked-anchor_seq}
        return {"status":"VALIDA_CON_ANCLA","message":"La cadena completa coincide con el ancla proporcionada.","count":checked,"anchor_sequence":anchor_seq}

    def export_anchor(self) -> bytes:
        with self.connect() as c:
            last=c.execute("SELECT sequence,event_hash FROM activity_log ORDER BY sequence DESC LIMIT 1").fetchone()
        anchor={"format":"labforense/anchor/1","sequence":last["sequence"] if last else 0,
                "event_hash":last["event_hash"] if last else ZERO_HASH,"exported_at_utc":utc_now(),
                "warning":"Guarde este archivo fuera del directorio de datos para que actúe como referencia independiente."}
        return (json.dumps(anchor,ensure_ascii=False,indent=2)+"\n").encode()

    def verify_all_artifacts(self, project_id: str | None = None) -> list[dict]:
        with self.connect() as c:
            if project_id:
                artifacts=[dict(r) for r in c.execute("SELECT * FROM artifacts WHERE project_id=? ORDER BY ingested_at_utc",(project_id,)).fetchall()]
                outputs=[dict(r) for r in c.execute("SELECT * FROM outputs WHERE project_id=? ORDER BY created_at_utc",(project_id,)).fetchall()]
            else:
                artifacts=[dict(r) for r in c.execute("SELECT * FROM artifacts ORDER BY ingested_at_utc").fetchall()]
                outputs=[dict(r) for r in c.execute("SELECT * FROM outputs ORDER BY created_at_utc").fetchall()]
        report=[]
        for a in artifacts:
            try:
                report.append({"type":"original","artifact_id":a["artifact_id"],"name":a["original_name"],**self.verify_artifact(a["artifact_id"])})
            except Exception as exc:
                report.append({"type":"original","artifact_id":a["artifact_id"],"name":a["original_name"],"status":"ERROR_VERIFICACION","message":str(exc)})
        for o in outputs:
            try:
                rel=safe_relative_path(o["rel_path"]); p=self.root/rel; cursor=self.root; blocked=False
                for part in rel.parts:
                    cursor=cursor/part
                    if cursor.is_symlink(): blocked=True; break
                resolved=p.resolve(strict=False)
                if blocked or self.root not in resolved.parents or not resolved.is_file():
                    status="FALTA_O_RUTA_BLOQUEADA"; actual=None
                else:
                    actual=sha256_file(resolved); status="CORRECTO" if actual==o["sha256"] else "MODIFICADO"
                report.append({"type":o["kind"],"output_id":o["output_id"],"name":o["filename"],"status":status,"expected":o["sha256"],"actual":actual})
            except Exception as exc:
                report.append({"type":o["kind"],"output_id":o["output_id"],"name":o["filename"],"status":"ERROR_VERIFICACION","message":str(exc)})
        return report

    def save_document_text(self, artifact_id: str, text: str, pages: int, status: str = "extraido", extraction: dict | None = None) -> str:
        a=self.get_artifact(artifact_id); p=self._project_dir(a["project_id"])/"derived"/f"{artifact_id}.txt"
        data=text.encode("utf-8"); p.write_bytes(data); rel=p.relative_to(self.root).as_posix()
        details={"artifact_id":artifact_id,"pages":pages,"sha256":sha256_bytes(data),"status":status}
        if extraction: details["extraction"]=extraction  # versión de la aplicación, biblioteca y avisos de lo no extraído
        with self.transaction() as c:
            c.execute("INSERT OR REPLACE INTO document_text VALUES (?,?,?,?,?,?)",(artifact_id,rel,pages,utc_now(),sha256_bytes(data),status))
            self._log(c,a["project_id"],"DOCUMENT_TEXT_EXTRACTED",details)
        return rel

    def search_document_text(self, project_id: str, query: str, context: int = 180) -> list[dict]:
        if not query.strip(): return []
        if len(query)>500 or context<40 or context>1000: raise LabError("Consulta documental o contexto fuera de límites.")
        with self.connect() as c:
            rows=c.execute("SELECT d.*,a.original_name FROM document_text d JOIN artifacts a ON a.artifact_id=d.artifact_id WHERE a.project_id=?",(project_id,)).fetchall()
        found=[]; needle=query.casefold()
        for row in rows:
            rel=safe_relative_path(row["rel_path"])
            p=self.root/rel
            cursor=self.root
            blocked=False
            for part in rel.parts:
                cursor=cursor/part
                if cursor.is_symlink(): blocked=True; break
            resolved=p.resolve(strict=False)
            if blocked or self.root not in resolved.parents or not resolved.is_file() or sha256_file(resolved)!=row["sha256"]: continue
            txt=resolved.read_text(encoding="utf-8",errors="replace")
            for m in __import__("re").finditer(__import__("re").escape(query),txt,__import__("re").I):
                start=max(0,m.start()-context); end=min(len(txt),m.end()+context)
                excerpt=txt[start:end].replace("\n"," ")
                page=None
                import re
                pages=list(re.finditer(r"\[\[PAGE:(\d+)\]\]",txt[:m.start()]))
                if pages: page=int(pages[-1].group(1))
                found.append({"artifact_id":row["artifact_id"],"filename":row["original_name"],"page":page,"excerpt":excerpt})
                if len(found)>=200: return found
        return found

    def project_overview(self, project_id: str) -> dict:
        with self.connect() as c:
            counts={}
            for table in ("artifacts","sources","claims","hypotheses","runs","outputs","missing_data"):
                counts[table]=c.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?",(project_id,)).fetchone()[0]
        return counts

    def backup_zip_to(self, output_path: str | Path) -> dict:
        """Create a hash-indexed ZIP on disk without loading all originals into RAM."""
        max_total=500*1024*1024
        target_raw=Path(output_path).expanduser()
        if target_raw.is_symlink():
            raise LabError("El destino del respaldo no puede ser un enlace simbólico.")
        target=target_raw.resolve(strict=False)
        for protected in (self.projects_dir.resolve(),(self.root/"imports").resolve()):
            if protected==target or protected in target.parents:
                raise LabError("El respaldo no puede guardarse dentro de originals/imports del almacén.")
        target.parent.mkdir(parents=True,exist_ok=True)
        before=self.verify_all_artifacts()
        bad_before=[item for item in before if item["status"]!="CORRECTO"]
        if bad_before:
            raise LabError("No se crea el respaldo: existen originales o derivados que no superan la verificación de integridad.")
        tmp_zip=None
        with tempfile.TemporaryDirectory(prefix="lf04-backup-") as td:
            db_copy=Path(td)/"labforense.sqlite3"
            with self.connect() as source, sqlite3.connect(db_copy) as destination:
                source.backup(destination)

            candidates=[(db_copy,"labforense.sqlite3")]
            total=db_copy.stat().st_size
            count=1
            for folder in (self.projects_dir,self.root/"imports"):
                if not folder.exists():
                    continue
                if folder.is_symlink():
                    raise LabError(f"Respaldo cancelado: {folder} es un enlace simbólico.")
                for path in sorted(folder.rglob("*")):
                    if path.is_symlink():
                        raise LabError(f"Respaldo cancelado: se encontró un enlace simbólico ({path}).")
                    if path.is_file():
                        count+=1; total+=path.stat().st_size
                        if count>10000:
                            raise LabError("El respaldo supera el máximo de 10 000 archivos.")
                        if total>max_total:
                            raise LabError("El respaldo supera el límite de 500 MB; divida el proyecto o realice copias por separado.")
                        candidates.append((path,path.relative_to(self.root).as_posix()))

            import hashlib
            sums=[]
            with tempfile.NamedTemporaryFile(prefix=".lf04-backup-",suffix=".zip",dir=target.parent,delete=False) as holder:
                tmp_zip=Path(holder.name)
            try:
                with zipfile.ZipFile(tmp_zip,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
                    for source_path,arcname in candidates:
                        digest=hashlib.sha256(); written=0
                        with source_path.open("rb") as src, archive.open(arcname,"w") as dst:
                            while True:
                                block=src.read(1024*1024)
                                if not block: break
                                written+=len(block); digest.update(block); dst.write(block)
                        if written!=source_path.stat().st_size:
                            raise LabError(f"El archivo cambió durante el respaldo; operación cancelada: {arcname}")
                        sums.append(f"{digest.hexdigest()}  {arcname}\n")
                    archive.writestr("SHA256SUMS","".join(sorted(sums)))
                os.replace(tmp_zip,target); tmp_zip=None
            finally:
                if tmp_zip and tmp_zip.exists(): tmp_zip.unlink(missing_ok=True)
        after=self.verify_all_artifacts()
        if any(item["status"]!="CORRECTO" for item in after):
            target.unlink(missing_ok=True)
            raise LabError("Se detectó un cambio en los originales/derivados durante el respaldo; el ZIP se descartó.")
        return {"path":str(target),"bytes":target.stat().st_size,"files":count}

    def backup_zip(self) -> bytes:
        """Compatibility helper for small in-memory downloads and unit tests."""
        with tempfile.TemporaryDirectory(prefix="lf04-backup-bytes-") as td:
            path=Path(td)/"backup.zip"
            self.backup_zip_to(path)
            return path.read_bytes()

    def migrate_from_03(self, old_base: str | Path) -> dict:
        """Importa proyectos y archivos 0.3 tras verificar cada hash; no modifica la fuente."""
        base=Path(old_base).expanduser().resolve(); old_db=base/"labforense.sqlite3"
        if not old_db.is_file(): raise LabError(f"No se encontró {old_db}.")
        with self.connect() as current:
            if current.execute("SELECT COUNT(*) FROM projects").fetchone()[0]:
                raise LabError("La migración 0.3 requiere un almacén 0.4 vacío para evitar mezclar o duplicar investigaciones.")
        report={"projects":0,"artifacts":0,"skipped":0,"errors":[]}
        old=sqlite3.connect(f"file:{old_db}?mode=ro",uri=True); old.row_factory=sqlite3.Row
        try:
            for pr in old.execute("SELECT * FROM projects").fetchall():
                new_id=self.create_project(pr["name"],objective="Importado desde LabForense 0.3",discipline="General",description=pr["description"],notes=f"ID original 0.3: {pr['project_id']}; creado: {pr['created_at_utc']}")
                report["projects"]+=1
                for f in old.execute("SELECT * FROM files WHERE project_id=?",(pr["project_id"],)).fetchall():
                    rel=safe_relative_path(f["relative_path"]); path=base/rel
                    cursor=base; blocked=False
                    for part in rel.parts:
                        cursor=cursor/part
                        if cursor.is_symlink(): blocked=True; break
                    resolved=path.resolve(strict=False)
                    if blocked or base not in resolved.parents or not resolved.is_file():
                        report["errors"].append({"file":f["original_filename"],"error":"Falta original o ruta simbólica/no confinada"}); continue
                    raw=resolved.read_bytes()
                    if sha256_bytes(raw)!=f["sha256"]: report["errors"].append({"file":f["original_filename"],"error":"Hash no coincide"}); continue
                    try:
                        migrated=self.ingest_bytes(new_id,f["original_filename"],raw,{
                            "migration":"LabForense 0.3","old_file_id":f["file_id"],
                            "source_title":f["source_title"],"institution":f["institution"],
                            "source_url":f["source_url"],"consulted_on":f["consulted_on"]})
                        report["artifacts"]+=1
                        source_title=(f["source_title"] or "").strip()
                        institution=(f["institution"] or "").strip()
                        source_url=(f["source_url"] or "").strip()
                        consulted=(f["consulted_on"] or "").strip()
                        if source_title or institution or source_url:
                            self.add_source(new_id,source_title or f["original_filename"],institution=institution,
                                url_original=source_url,consulted_date=consulted,format=Path(f["original_filename"]).suffix.lstrip("."),
                                acquisition_method="migración desde LabForense 0.3",
                                limitations="Metadatos heredados de 0.3; no se han vuelto a verificar externamente.",
                                notes=f"Registro histórico del archivo 0.3 {f['file_id']}.",artifact_id=migrated["artifact_id"])
                    except DuplicateArtifactError: report["skipped"]+=1
            # Copy legacy DB snapshot byte-for-byte for provenance (not opened by 0.4).
            snapshot_dir=self.root/"imports"/"labforense_03"; snapshot_dir.mkdir(parents=True,exist_ok=True)
            snap=snapshot_dir/f"labforense_03_{utc_now().replace(':','').replace('-','')}.sqlite3"
            shutil.copy2(old_db,snap)
            with self.transaction() as c:
                self._log(c,None,"MIGRATION_03_COMPLETED",{"projects":report["projects"],"artifacts":report["artifacts"],"skipped":report["skipped"],"errors":len(report["errors"]),"snapshot":snap.relative_to(self.root).as_posix()})
        finally: old.close()
        return report
