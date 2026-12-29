#!/usr/bin/python3 -I
"""Stand-in for Boxa's launcher. It starts and stops entries in boxes.json. While fake/hold exists a
start waits, while fake/fail exists it fails."""
import json,sys,time
from pathlib import Path
F=Path("/home/tester/fake")
def log(*words):
    with (F/"launcher.log").open("a") as f: f.write(json.dumps([time.time(),*words])+"\n")
p=Path("/home/tester/fake/boxes.json"); b=json.loads(p.read_text())
if sys.argv[1]=="--t3-start":
    log("start",sys.argv[3])
    while (F/"hold").exists(): time.sleep(.05)
    if (F/"fail").exists(): sys.exit(1)
    b=json.loads(p.read_text())
    n=next(k for k,v in b.items() if v["root"]==sys.argv[3]); b[n]["running"]=True; b[n]["started"]=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())
    o=Path("/home/tester/fake/opt"); o.unlink(missing_ok=True); o.symlink_to(sys.argv[2])
elif sys.argv[1:]==["stop","--shared-if-idle"]: print("boxa-stop 1 shared ok"); sys.exit(0)
elif sys.argv[1]=="stop":
    x=b["boxa-"+sys.argv[2]]
    if sys.argv[3:]!=["--expect-id",x["id"],"--expect-started",x.get("started","2026-01-01T00:00:00Z")]: sys.exit(1)
    x["running"]=False; __import__("subprocess").run(["pkill","-f","port 38429"],stdout=-3)
    print("boxa-stop 1",x["id"],"result stopped",flush=True)
else: sys.exit(1)
p.write_text(json.dumps(b))
log("done",*sys.argv[1:])
