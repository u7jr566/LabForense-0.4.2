from __future__ import annotations
import json, sqlite3, tempfile, zipfile
from decimal import Decimal
from pathlib import Path
import pytest
from app.store import Store, LabError, DuplicateArtifactError
from app.planner import build_plan
from app.simulation import monte_carlo, deterministic_scenarios, sensitivity, evaluate_formula, SimulationError
from app.tabular import DataTable, profile_table, aggregate_decimal, compare_tables, pearson, linear_regression, DataError
from app.backup import restore_backup


def test_projects_are_separate_and_editable(tmp_path):
    s=Store(tmp_path/"data")
    a=s.create_project("Caso A",discipline="Legal")
    b=s.create_project("Caso B",discipline="Ciencia")
    s.add_source(a,"Fuente A")
    assert s.project_overview(a)["sources"]==1
    assert s.project_overview(b)["sources"]==0
    s.update_project(a,objective="Objetivo nuevo")
    assert s.get_project(a)["objective"]=="Objetivo nuevo"


def test_ingest_hash_duplicate_and_tamper_block(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Integridad")
    content=b"id,value\n001,10\n002,20\n"
    a=s.ingest_bytes(pid,"demo.csv",content)
    assert a["sha256"] and s.verify_artifact(a["artifact_id"])["status"]=="CORRECTO"
    with pytest.raises(DuplicateArtifactError): s.ingest_bytes(pid,"same.csv",content)
    path=s.resolve_artifact(a); path.chmod(0o600); path.write_bytes(content+b"003,30\n")
    assert s.verify_artifact(a["artifact_id"])["status"]=="MODIFICADO"


def test_sources_gaps_claims_and_ach(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("ACH")
    sid=s.add_source(pid,"Informe público",institution="Institución",url_original="https://example.org")
    gap=s.add_gap(pid,"Falta serie 2020-2022","Necesaria para comparar", "INEC")
    s.update_gap(gap,"consultado","No disponible en la ficha consultada")
    cid=s.add_claim(pid,"La afirmación X",status="E",confidence="INSUFICIENTE")
    hid=s.add_hypothesis(pid,"H1","Explicación alternativa")
    s.add_claim_evidence(cid,sid,None,"p. 3","contexto","Documento atribuye X")
    s.add_ach_row(cid,hid,"Doc 1, p. 3","no_discriminante","No distingue H1 de H2","Buscar expediente íntegro")
    assert len(s.list_claims(pid))==1 and len(s.list_hypotheses(pid))==1
    assert s.list_gaps(pid)[0]["status"]=="consultado"


def test_activity_chain_anchor_and_cut_detection(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Bitácora")
    s.add_source(pid,"S1"); s.add_source(pid,"S2")
    assert s.verify_log()["status"]=="VALIDA_SIN_ANCLA"
    anchor=json.loads(s.export_anchor())
    assert s.verify_log(anchor)["status"]=="VALIDA_CON_ANCLA"
    with s.transaction() as c:
        c.execute("DELETE FROM activity_log WHERE sequence=(SELECT MAX(sequence) FROM activity_log)")
    assert s.verify_log()["status"]=="VALIDA_SIN_ANCLA"
    assert s.verify_log(anchor)["status"]=="INCONSISTENTE"


def test_research_planner_creates_queries_without_network():
    plan=build_plan("empleo y desempleo Ecuador",discipline="Estadística",jurisdiction="Ecuador",period="2020-2025",evidence_type="datos estadísticos",expected_format="CSV/XLSX")
    assert plan["recommended_sources"]
    assert any("site:" in x["query"] for x in plan["search_queries"])
    assert "No se consultó Internet" in plan["notice"]


def test_safe_formula_and_reject_python_code():
    assert evaluate_formula("cost * quantity + 5",{"cost":10,"quantity":3})==35
    assert evaluate_formula("sqrt(x**2)",{"x":-4})==4
    for bad in ["__import__('os').system('id')","open('x')","x.__class__","(lambda:1)()"]:
        with pytest.raises(SimulationError): evaluate_formula(bad,{"x":1})


def test_scenarios_sensitivity_and_monte_carlo_reproducible():
    scenarios=deterministic_scenarios("cost * qty",{"base":{"cost":10,"qty":10},"optimista":{"cost":9,"qty":12},"pesimista":{"cost":12,"qty":8}})
    assert scenarios["scenarios"]["base"]["result"]==100
    sens=sensitivity("a*b",{"a":10,"b":5},{"a":{"low":5,"high":15}},steps=5)
    assert sens["sensitivity"]["a"]["impact_range"]==50
    variables={"x":{"distribution":"uniform","low":1,"high":2},"y":{"distribution":"fixed","value":3}}
    one=monte_carlo("x*y",variables,iterations=500,seed=123)
    two=monte_carlo("x*y",variables,iterations=500,seed=123)
    assert one["summary"]==two["summary"]
    assert one["summary"]["iterations"]==500


def test_tabular_profile_decimal_and_comparison():
    table=DataTable(["code","group","amount"],[["001","A","1 234,50"],["002","A","2 000,50"],["003","B","N/D"],["004","B","bad"]],"CSV")
    profile=profile_table(table,decimal_sep=",",thousands_sep=" ")
    assert profile["rows"]==4 and profile["duplicate_rows"]==0
    agg=aggregate_decimal(table,"group","amount",","," ")
    assert next(x for x in agg["groups"] if x["category"]=="A")["sum_exact"]=="3235.00"
    assert agg["counts"]["not_available"]==1 and agg["counts"]["invalid"]==1
    other=DataTable(["code","group","amount"],[["001","A","1234.5"],["003","B","0"]],"CSV")
    cmp=compare_tables(table,other,"code")
    assert cmp["new_rows"]==0 and cmp["deleted_rows"]==2 and cmp["changed_rows"]==2


def test_correlations_regression():
    assert pearson([1,2,3],[2,4,6])==pytest.approx(1.0)
    reg=linear_regression([1,2,3],[3,5,7])
    assert reg["slope"]==pytest.approx(2.0) and reg["intercept"]==pytest.approx(1.0) and reg["r_squared"]==pytest.approx(1.0)


def test_backup_restore_verifies_hashes_and_rejects_traversal(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Backup")
    s.ingest_bytes(pid,"demo.txt",b"contenido sintetico")
    archive=s.backup_zip(); backup=tmp_path/"backup.zip"; backup.write_bytes(archive)
    result=restore_backup(backup,tmp_path/"restored")
    assert result["status"]=="RESTORED_TO_NEW_DIRECTORY"
    assert (tmp_path/"restored"/"labforense.sqlite3").is_file()
    malicious=tmp_path/"bad.zip"
    with zipfile.ZipFile(malicious,"w") as z:
        z.writestr("../escape.txt",b"x")
        z.writestr("SHA256SUMS", "" )
    with pytest.raises(LabError): restore_backup(malicious,tmp_path/"bad-restore")


def test_cli_verify_runs_without_streamlit_import(tmp_path):
    from app.cli import main
    s=Store(tmp_path/"data"); s.create_project("CLI")
    rc=main(["verify","--data-dir",str(tmp_path/"data")])
    assert rc==0


def test_reports_json_markdown_csv_html_and_pdf(tmp_path):
    from app.reports import build_report, to_json, to_markdown, to_csv, to_html, to_pdf
    s=Store(tmp_path/"data"); pid=s.create_project("Informe")
    s.add_source(pid,"=malicious formula title",url_original="https://example.org")
    s.add_claim(pid,"Afirmación sintética",status="E")
    report=build_report(s,pid)
    assert b"labforense/report/1" not in to_json(report) or b"schema" in to_json(report)
    assert b"Informe" in to_markdown(report)
    csv_data=to_csv(report)
    assert b"\t=malicious formula title" in csv_data
    assert b"<pre>" in to_html(report)
    pytest.importorskip("reportlab")
    pdf=to_pdf(report)
    assert pdf.startswith(b"%PDF")


def test_migrate_03_checks_original_hash_and_keeps_source_untouched(tmp_path):
    old=tmp_path/"old03"; (old/"proyectos"/"p1"/"raw").mkdir(parents=True)
    content=b"a,b\n001,2\n"
    import hashlib
    digest=hashlib.sha256(content).hexdigest()
    (old/"proyectos"/"p1"/"raw"/"f1.csv").write_bytes(content)
    db=sqlite3.connect(old/"labforense.sqlite3")
    db.executescript("""
      CREATE TABLE projects(project_id TEXT PRIMARY KEY,name TEXT,description TEXT,created_at_utc TEXT);
      CREATE TABLE files(file_id TEXT PRIMARY KEY,project_id TEXT,original_filename TEXT,relative_path TEXT,size_bytes INTEGER,sha256 TEXT,ingested_at_utc TEXT,source_title TEXT,institution TEXT,source_url TEXT,consulted_on TEXT);
      INSERT INTO projects VALUES ('p1','Proyecto antiguo','Descripción','2026-01-01T00:00:00Z');
    """)
    db.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?)",("f1","p1","f1.csv","proyectos/p1/raw/f1.csv",len(content),digest,"2026-01-01T00:00:00Z","Origen","Institución","https://example.org","2026-01-02"))
    db.commit(); db.close()
    old_before=(old/"labforense.sqlite3").read_bytes()
    s=Store(tmp_path/"new04"); report=s.migrate_from_03(old)
    assert report["projects"]==1 and report["artifacts"]==1 and not report["errors"]
    assert (old/"labforense.sqlite3").read_bytes()==old_before
    assert s.verify_all_artifacts()[0]["status"]=="CORRECTO"
    migrated_sources=s.list_sources(s.list_projects()[0]["project_id"])
    assert migrated_sources and migrated_sources[0]["title"]=="Origen"
    assert migrated_sources[0]["acquisition_method"]=="migración desde LabForense 0.3"


def test_number_parsing_requires_explicit_scientific_currency_and_percent():
    from app.tabular import parse_decimal
    assert str(parse_decimal("1 234,50",","," "))=="1234.50"
    assert str(parse_decimal("1'234.50",".","'"))=="1234.50"
    assert str(parse_decimal("(10)",",",""))=="-10"
    with pytest.raises(DataError): parse_decimal("1e5",".","")
    assert str(parse_decimal("1e5",".","",allow_scientific=True))=="1E+5"
    with pytest.raises(DataError): parse_decimal("$10",".","")
    assert parse_decimal("$10",".","",allow_currency=True)==10
    with pytest.raises(DataError): parse_decimal("10%",".","")
    assert parse_decimal("10%",".","",allow_percent=True)==Decimal("0.1")


def test_anchor_only_covers_prefix_and_reports_unanchored_tail(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Ancla parcial")
    s.add_source(pid,"Fuente 1")
    old_anchor=json.loads(s.export_anchor())
    s.add_source(pid,"Fuente 2")
    result=s.verify_log(old_anchor)
    assert result["status"]=="VALIDA_CON_ANCLA_PARCIAL"
    assert result["unanchored_events"]==1
    complete=json.loads(s.export_anchor())
    assert s.verify_log(complete)["status"]=="VALIDA_CON_ANCLA"
    assert s.verify_log([])["status"]=="INDETERMINADA"


def test_run_manifest_references_hashed_result_without_duplicating_payload(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Manifiesto")
    result={"answer":42,"rows":3}
    rid=s.record_run(pid,"test","Ejecución sintética",{"input":"synthetic"},result)
    run=next(x for x in s.list_runs(pid) if x["run_id"]==rid)
    manifest=json.loads(run["manifest_json"])
    assert "result" in manifest and manifest["result"]["sha256"]
    assert "answer" not in manifest["result"]
    result_file=s.root/manifest["result"]["relative_path"]
    import hashlib
    assert hashlib.sha256(result_file.read_bytes()).hexdigest()==manifest["result"]["sha256"]
    outputs=s.verify_all_artifacts(pid)
    assert len(outputs)==2 and all(x["status"]=="CORRECTO" for x in outputs)


def test_readonly_sql_rejects_external_scan_and_multiple_statements():
    from app.duckdb_tools import run_readonly_query
    table=DataTable(["x"],[["1"]],"CSV")
    for query in ["SELECT * FROM read_csv_auto('/etc/passwd')", "SELECT * FROM dataset; DROP TABLE dataset", "SELECT * FROM dataset JOIN read_parquet('x') ON 1=1"]:
        with pytest.raises(DataError): run_readonly_query(table,query)


def test_restore_bad_hash_does_not_leave_partial_files(tmp_path):
    backup=tmp_path/"bad-hash.zip"
    import hashlib
    with zipfile.ZipFile(backup,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("nested/data.txt",b"alterado")
        z.writestr("labforense.sqlite3",b"not a sqlite database")
        z.writestr("SHA256SUMS",f"{'0'*64}  nested/data.txt\n{'0'*64}  labforense.sqlite3\n")
    dest=tmp_path/"empty-dest"; dest.mkdir()
    with pytest.raises(LabError): restore_backup(backup,dest)
    assert list(dest.iterdir())==[]


def test_report_bundle_shares_one_run_id_across_all_formats(tmp_path):
    from app.reports import save_report_bundle
    s=Store(tmp_path/"data"); pid=s.create_project("Paquete común")
    s.add_source(pid,"Fuente sintética",url_original="https://example.org")
    run_id,payloads,report=save_report_bundle(s,pid)
    assert set(payloads)=={"md","json","csv","html","pdf"}
    assert report["report_run_id"]==run_id
    assert run_id.encode() in payloads["md"]
    data=json.loads(payloads["json"])
    assert data["report_run_id"]==run_id and data["report_format"]=="json"
    assert run_id.encode() in payloads["csv"]
    files=s.verify_all_artifacts(pid)
    assert all(x["status"]=="CORRECTO" for x in files)
    report_outputs=[x for x in files if x["type"].startswith("report_")]
    assert len(report_outputs)==5


def test_welch_t_test_reports_statistics_and_assumptions():
    from app.tabular import welch_t_test
    result=welch_t_test([10,11,9,10],[13,14,12,15,13])
    assert result["n_group_a"]==4 and result["n_group_b"]==5
    assert result["mean_difference_a_minus_b"]==pytest.approx(-3.4)
    assert 0 <= result["p_value_two_tailed"] <= 1
    assert "independientes" in result["warning"]
    assert "causalidad" in result["warning"]


def test_welch_t_test_rejects_invalid_groups():
    from app.tabular import welch_t_test
    with pytest.raises(DataError): welch_t_test([1],[2,3])
    with pytest.raises(DataError): welch_t_test([1,2],[True,3])
    with pytest.raises(DataError): welch_t_test([1,1],[2,2])


def test_simulation_rejects_text_booleans_and_resource_overrides():
    from app.simulation import sample_distribution
    import random
    with pytest.raises(SimulationError):
        sample_distribution({"distribution":"fixed","value":"12"},random.Random(1))
    with pytest.raises(SimulationError):
        sample_distribution({"distribution":"uniform","low":False,"high":1},random.Random(1))
    with pytest.raises(SimulationError):
        monte_carlo("x",{"x":{"distribution":"fixed","value":1}},iterations=50001)
    with pytest.raises(SimulationError):
        monte_carlo("x",{f"v{i}":{"distribution":"fixed","value":1} for i in range(16)},iterations=100)


def test_sensitivity_rejects_string_bounds():
    with pytest.raises(SimulationError):
        sensitivity("x",{"x":1},{"x":{"low":"0","high":2}},steps=5)


def test_backup_restore_accepts_highly_compressible_original(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Archivo repetitivo")
    raw=(b"texto sintetico repetido\n"*50000)
    s.ingest_bytes(pid,"repetitivo.txt",raw)
    archive=s.backup_zip(); path=tmp_path/"repetitivo.zip"; path.write_bytes(archive)
    result=restore_backup(path,tmp_path/"repetitivo-restored")
    assert result["status"]=="RESTORED_TO_NEW_DIRECTORY"
    assert (tmp_path/"repetitivo-restored"/"projects"/pid/"originals").is_dir()


def test_backup_refuses_artifact_that_fails_integrity(tmp_path):
    s=Store(tmp_path/"data"); pid=s.create_project("Backup íntegro")
    a=s.ingest_bytes(pid,"original.txt",b"original")
    path=s.resolve_artifact(a); path.chmod(0o600); path.write_bytes(b"cambio")
    with pytest.raises(LabError,match="integridad"):
        s.backup_zip()


def test_decimal_aggregation_keeps_more_than_28_digits_exact():
    huge="9"*38
    table=DataTable(["group","amount"],[["all",huge],["all",huge]],"CSV")
    result=aggregate_decimal(table,"group","amount",".")
    assert result["groups"][0]["sum_exact"]=="1"+"9"*37+"8"


def test_percentage_conversion_preserves_parser_precision():
    from app.tabular import parse_decimal
    value="9"*38+"%"
    parsed=parse_decimal(value,".","",allow_percent=True)
    assert len(parsed.as_tuple().digits)>=38


def test_simulation_caps_nonfinite_and_extreme_outputs():
    with pytest.raises(SimulationError): evaluate_formula("exp(700)",{})
    with pytest.raises(SimulationError): evaluate_formula("x",{"x":1e101})
    with pytest.raises(SimulationError):
        monte_carlo("x",{"x":{"distribution":"normal","mean":1e100,"sd":1e100}},iterations=100)
