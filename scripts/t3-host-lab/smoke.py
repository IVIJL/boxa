"""Test the live picker for explicitly selected projects without opening a browser."""
import http.client
import json
from pathlib import Path
import re
import subprocess as sp
import sys
import urllib.parse

origin = "http://127.0.0.1:39831"
lab = Path.home()/".local/state/boxa/t3-host-lab"
launch = Path(__file__).resolve().with_name("launch.py")
web = "http://127.0.0.1:39830"

def get(port,route):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    c.request("GET",route)
    res=c.getresponse()
    assert res.status==200
    return res.read().decode()

def post(path,body,session="",source=origin,expect=200):
    c = http.client.HTTPConnection("127.0.0.1",39831,timeout=140)
    c.request("POST",path,body=json.dumps(body),headers={"Content-Type":"application/json","Origin":source,"X-Boxa":session})
    res=c.getresponse()
    data=json.loads(res.read())
    assert res.status==expect, (path,res.status,data.get("error",""))
    return data

def main(names):
    if not names or len(set(names)) != len(names) or any(
            Path(n).name != n or n in ("",".","..") for n in names):
        raise SystemExit("Supply distinct catalog Project names to open.")
    script=re.search('src="(/assets/boxa-lab-\\w+.js)"',get(39830,"/")).group(1)
    assert 'data-boxa-picker' in get(39830,script)
    assert 'id="picker"' in get(39831,"/")
    assert 'selectProject' in get(39831,"/picker.js")
    assert '.row' in get(39831,"/panel.css")
    link=sp.check_output([sys.executable,"-IB",launch,"--pair"],text=True).strip()
    body={"ticket":urllib.parse.parse_qs(urllib.parse.urlsplit(link).fragment)["launch"][0]}
    result=post("/launch",body)
    assert result["url"].startswith(web+"/pair#token=")
    session=result["session"]
    post("/launch",body,expect=401)
    post("/projects",{},expect=401)
    post("/projects",{},session,web,expect=403)
    post("/open",{"id":"../../etc"},session,expect=400)
    post("/open",{"id":"f"*64},session,expect=400)
    post("/open",{"id":"f"*64,"path":"/tmp"},session,expect=400)
    def catalog():
        items = post("/projects",{},session)["projects"]
        rows = {}
        for name in names:
            matches = [p for p in items if p["name"]==name]
            if len(matches) != 1:
                raise SystemExit("Unknown or ambiguous Project name: " + name)
            rows[name] = matches[0]
        return rows
    rows=catalog()
    print("assets+access OK; catalog",len(rows),[(n,rows[n]["running"],rows[n]["added"]) for n in names],flush=True)
    env=(lab/"data/userdata/environment-id").read_text().strip()
    def choose(n):
        info=post("/open",{"id":rows[n]["id"]},session)
        assert info["environment"]==env and info["name"]==n
        page="/"+env+"/"+info["thread"]
        assert script in get(39830,page)
        print(n,"opened",info["thread"],flush=True)
        return info["thread"]
    first=list(map(choose,names))
    assert first==list(map(choose,names))
    assert len(set(first))==len(names)
    rows=catalog()
    assert all(rows[n]["added"] and rows[n]["running"] for n in names)
    print("reopen OK")

if __name__=="__main__":
    main(sys.argv[1:])
