#!/usr/bin/python3 -I
import json,sys,secrets
from pathlib import Path
p=Path("/home/tester/fake/boxes.json"); b=json.loads(p.read_text())
if sys.argv[1]=="--t3-start":
    n=next(k for k,v in b.items() if v["root"]==sys.argv[3]); b[n]["running"]=True
    o=Path("/home/tester/fake/opt"); o.unlink(missing_ok=True); o.symlink_to(sys.argv[2])
elif sys.argv[1]=="stop": b["boxa-"+sys.argv[2]]["running"]=False; __import__("subprocess").run(["pkill","-f","port 38429"])
else: sys.exit(1)
p.write_text(json.dumps(b))
with open("/home/tester/fake/launcher.log","a") as f: f.write(" ".join(sys.argv[1:])+"\n")
