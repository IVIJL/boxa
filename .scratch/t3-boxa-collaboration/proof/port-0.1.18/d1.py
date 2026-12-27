import json,subprocess as sp,sys,time
sys.path.insert(0,"/w/e2e")
from pick import post,session
from pathlib import Path
H=Path.home(); F=H/"fake"; LAB=H/".local/state/boxa/t3-host-lab"
def log(n=3): print("  picker.log:",(LAB/"picker.log").read_text().splitlines()[-n:])
s=session()["session"]; rows={p["name"]:p for p in post("/projects",{},s)["projects"]}
# Compose preference
(H/"Projekty/sample/compose.yaml").write_text("services: {}\n")
post("/auto",{"id":rows["sample"]["id"],"enabled":True},s)
r=post("/control",{"action":"stop","id":rows["sample"]["id"]},s); print("stop preview",r.get("items")); print("stopped",post("/control",{"action":"stop","id":rows["sample"]["id"],"confirm":r["confirm"]},s))
(F/"docker.log").write_text("")
state=post("/sleep",{},s); sample=next(p for p in state["projects"] if p["sleeping"])
print("wake",post("/wake",{"environment":state["environment"],"project":sample["id"],"instance":sample["instances"][0],"model":"gpt-6.3-astra"},s))
time.sleep(1); print("compose",[json.loads(l)[1] for l in (F/"docker.log").read_text().splitlines() if '"compose"' in l])
print("wrong route",post("/wake",{"environment":state["environment"],"project":sample["id"],"instance":"codex-host","model":"gpt-6.3-astra"},s,expect=0))
# A turn waiting for approval blocks shutdown and keeps the computer awake
node="""const {connect,cli,q,finish,id,wait}=require("/w/e2e/turn.cjs");(async()=>{const s=JSON.parse(cli(["auth","session","issue","--scope","orchestration:read","--scope","orchestration:operate","--label","e","--ttl","120s","--json"]));const c=await connect(s);
const t=q("select thread_id i from orchestration_v2_projection_threads where title='E2E claudeAgent Boxa'")[0].i;const n=q("select count(*) n from orchestration_v2_projection_runs where thread_id=?",t)[0].n;
await c.rpc("orchestration.dispatchCommand",{type:"thread.runtime-mode.set",commandId:id(),threadId:t,runtimeMode:"approval-required"}).catch(e=>console.log(e.message.slice(0,200)));
await c.rpc("orchestration.dispatchCommand",{type:"message.dispatch",createdBy:"user",creationSource:"web",commandId:id(),threadId:t,messageId:id(),text:"RUNTOOL waiting",attachments:[],dispatchMode:{type:"start_immediately"}});
console.log("waiting");await wait(9000);console.log("resolved",JSON.stringify(await finish(c,t,n+1)));c.ws.close();cli(["auth","session","revoke",s.sessionId]);})()"""
p=sp.Popen(["node","--no-warnings","-e",node],stdout=sp.PIPE,text=True); time.sleep(4.5)
print("quit while working",post("/quit",{},s,expect=0)); log(); print(p.communicate()[0].strip()); time.sleep(6); log(1)
q=post("/quit",{},s); print("quit preview",q.get("items",q)); print("quit",post("/quit",{"confirm":q["confirm"]},s))
time.sleep(1.5); print("server gone",sp.run(["pgrep","-af","runtime-0.1.18|--picker|--watch"],capture_output=True,text=True).stdout or "yes", {k:v["running"] for k,v in json.loads((F/"boxes.json").read_text()).items()}, "pid file",(LAB/"host.pid").exists())
