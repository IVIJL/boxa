import hashlib,json,sqlite3,sys
from pathlib import Path
base=Path(sys.argv[1]).absolute(); u=base/"userdata"
db=sqlite3.connect((u/"statev2.sqlite").as_uri()+"?mode=ro",uri=True)
T="orchestration_v2_projection_"
out={"environment":(u/"environment-id").read_text().strip(),
 "projects":sorted(db.execute("select project_id,workspace_root,title,deleted_at,archived_at from projection_projects")),
 "threads":[],"messages":{},"attachments":{},"runs":sorted(db.execute(f"select run_id,thread_id,status,completed_at from {T}runs"))}
for i,p,t,m,im,pay in sorted(db.execute(f"select thread_id,project_id,title,runtime_mode,interaction_mode,payload_json from {T}threads")):
    pay=json.loads(pay); out["threads"].append([i,p,t,m,im,pay.get("modelSelection"),pay.get("settledAt"),pay.get("settledOverride"),pay.get("worktreePath")])
for i,t,r,pay in db.execute(f"select message_id,thread_id,role,payload_json from {T}messages"):
    pay=json.loads(pay); out["messages"][i]=[t,r,pay.get("text"),pay.get("attachments")]
for f in sorted((u/"attachments").iterdir()):
    if not f.name.startswith("pending"): out["attachments"][f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
out["settings"]=json.loads((u/"settings.json").read_text())
out["routes"]=json.loads((base.parent/"routes.json").read_text())
json.dump(out,open(sys.argv[2],"w"),indent=1,sort_keys=True)
print("snap",sys.argv[2],"migration",db.execute("select max(migration_id) from effect_sql_migrations").fetchone()[0],{k:len(v) for k,v in out.items() if k!="environment"})
