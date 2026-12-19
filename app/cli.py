from __future__ import annotations
import argparse, json, sys
from pathlib import Path
from .store import Store, LabError
from .backup import restore_backup

def main(argv=None) -> int:
    parser=argparse.ArgumentParser(prog="labforense",description="Verificación y administración de LabForense 0.4 sin Streamlit.")
    sub=parser.add_subparsers(dest="command",required=True)
    v=sub.add_parser("verify",help="Verifica originales y bitácora.")
    v.add_argument("--data-dir",required=True); v.add_argument("--anchor",help="Archivo JSON de ancla exportado y conservado fuera del almacén."); v.add_argument("--project",help="ID de investigación opcional.")
    b=sub.add_parser("backup",help="Genera respaldo ZIP con SHA256SUMS.")
    b.add_argument("--data-dir",required=True); b.add_argument("--output",required=True)
    r=sub.add_parser("restore",help="Restaura en un directorio nuevo o vacío, sin sobrescribir.")
    r.add_argument("--backup",required=True); r.add_argument("--destination",required=True)
    m=sub.add_parser("migrate-03",help="Importa proyectos y originales de una carpeta LabForense 0.3.")
    m.add_argument("--source",required=True,help="Carpeta 0.3 que contiene labforense.sqlite3 y proyectos/.")
    m.add_argument("--data-dir",required=True,help="Almacén nuevo de 0.4.")
    args=parser.parse_args(argv)
    try:
        if args.command=="restore":
            print(json.dumps(restore_backup(args.backup,args.destination),ensure_ascii=False,indent=2)); return 0
        store=Store(args.data_dir)
        if args.command=="verify":
            anchor=None
            if args.anchor:
                anchor=json.loads(Path(args.anchor).read_text(encoding="utf-8"))
            files=store.verify_all_artifacts(args.project)
            log=store.verify_log(anchor)
            artifacts_ok=all(f["status"]=="CORRECTO" for f in files)
            log_ok=log["status"] in ("VALIDA_CON_ANCLA","VALIDA_SIN_ANCLA","VALIDA_CON_ANCLA_PARCIAL")
            if not artifacts_ok or not log_ok: overall="ERROR"; code=2
            elif log["status"]=="VALIDA_SIN_ANCLA": overall="OK_CON_ADVERTENCIA_SIN_ANCLA"; code=0
            elif log["status"]=="VALIDA_CON_ANCLA_PARCIAL": overall="OK_CON_COLA_NO_ANCLADA"; code=1
            else: overall="OK_CON_ANCLA_COMPLETA"; code=0
            result={"artifact_results":files,"log":log,"overall":overall,
                    "warning":log["message"] if log["status"] in ("VALIDA_SIN_ANCLA","VALIDA_CON_ANCLA_PARCIAL") else None}
            print(json.dumps(result,ensure_ascii=False,indent=2)); return code
        if args.command=="backup":
            result=store.backup_zip_to(args.output)
            print(json.dumps(result,ensure_ascii=False)); return 0
        if args.command=="migrate-03":
            result=store.migrate_from_03(args.source)
            print(json.dumps(result,ensure_ascii=False,indent=2)); return 0 if not result["errors"] else 2
    except (LabError,ValueError,OSError,json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}",file=sys.stderr); return 2
    return 2

if __name__=="__main__": raise SystemExit(main())
