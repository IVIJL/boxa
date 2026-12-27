"""Writes everything a client switch must not change as JSON. Needs a stopped Lab.  snap.py LAB OUT"""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

lab, out = Path(sys.argv[1]), Path(sys.argv[2])
user = lab / "data/userdata"
db = sqlite3.connect((user / "statev2.sqlite").as_uri() + "?mode=ro", uri=True)
T = "orchestration_v2_projection_"


def sha(data):
    return hashlib.sha256(data).hexdigest()


threads = {}
for key, project, title, mode, payload in db.execute(f"select thread_id,project_id,title,runtime_mode,payload_json from {T}threads"):
    data = json.loads(payload)
    threads[key] = [project, title, mode, data.get("modelSelection"), data.get("settledAt"), data.get("settledOverride")]
messages = {}
for key, thread, role, payload in db.execute(f"select message_id,thread_id,role,payload_json from {T}messages"):
    data = json.loads(payload)
    messages[key] = [thread, role, data.get("text"), data.get("attachments")]
files = sorted((user / "attachments").iterdir())
settings = json.loads((user / "settings.json").read_text())
snapshot = {
    "schema": sha("\n".join(sorted(row[0] or "" for row in db.execute("select sql from sqlite_master"))).encode()),
    "userVersion": db.execute("pragma user_version").fetchone()[0],
    "migrations": [list(row) for row in db.execute("select * from effect_sql_migrations order by 1")],
    "dataVersion": (lab / "data/boxa-t3-version").read_text().strip(),
    "environment": (user / "environment-id").read_text().strip(),
    "projects": sorted(map(list, db.execute("select project_id,workspace_root,title,deleted_at,archived_at from projection_projects"))),
    "threads": threads,
    "messages": messages,
    "runs": sorted(map(list, db.execute(f"select run_id,thread_id,status,completed_at from {T}runs"))),
    # T3 uploads the pictures of a draft again whenever it opens the thread, with any client.
    "attachments": {file.name: sha(file.read_bytes()) for file in files if not file.name.startswith("pending-")},
    "settings": settings,
    "routes": json.loads((lab / "routes.json").read_text()),
    "preferences": [json.loads((lab / name).read_text()) for name in ("preferences.json", "desktop.json")],
}
out.write_text(json.dumps(snapshot, indent=1, sort_keys=True))
print(out.name, "migrations", len(snapshot["migrations"]), "last", snapshot["migrations"][-1][:2], "schema", snapshot["schema"][:12],
      "user_version", snapshot["userVersion"], {key: len(snapshot[key]) for key in ("projects", "threads", "messages", "runs", "attachments")},
      "uploads of drafts", sum(file.name.startswith("pending-") for file in files))
