import http.client
import json
import subprocess as sp
import sys
import urllib.parse
from pathlib import Path

O="http://127.0.0.1:39831"; L=Path.home()/".local/share/boxa/scripts/t3-host-lab/launch.py"
def post(path,body,session="",expect=200):
    c=http.client.HTTPConnection("127.0.0.1",39831,timeout=280)
    c.request("POST",path,body=json.dumps(body),headers={"Content-Type":"application/json","Origin":O,"X-Boxa":session})
    r=c.getresponse(); d=json.loads(r.read())
    if expect and r.status!=expect: print("!!",path,r.status,d)
    return d
def session():
    link=sp.check_output([sys.executable,"-IB",L,"--pair"],text=True).strip()
    return post("/launch",{"ticket":urllib.parse.parse_qs(urllib.parse.urlsplit(link).fragment)["launch"][0]})
if __name__=="__main__":
    s=session()["session"]
    rows={p["name"]:p for p in post("/projects",{},s)["projects"]}
    print({n:(p.get("running"),p.get("added")) for n,p in rows.items()})
    for n in sys.argv[1:]: print(n,post("/open",{"id":rows[n]["id"]},s))
    print("sleep",post("/sleep",{},s))
