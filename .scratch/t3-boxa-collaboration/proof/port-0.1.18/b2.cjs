// Wake on the first send, one turn, host ceiling.
const page=require("/w/e2e/cdp.cjs"); const fs=require("node:fs"); const {q}=require("/w/e2e/turn.cjs");
const F=process.env.HOME+"/fake/"; const boxes=()=>JSON.parse(fs.readFileSync(F+"boxes.json"));
const editor='document.querySelector("[contenteditable=true]")';
(async()=>{const p=await page();
 const env=await p.js('fetch("/.well-known/t3/environment").then(r=>r.json()).then(x=>x.environmentId)');
 const thr=q("select t.thread_id i,p.workspace_root r,t.title,t.payload_json j from orchestration_v2_projection_threads t join projection_projects p using(project_id) where t.deleted_at is null");
 const second=thr.find(t=>t.r.endsWith("/second")); console.log("title before",second.title);
 const b=boxes(); b["boxa-second"].running=false; fs.writeFileSync(F+"boxes.json",JSON.stringify(b)); fs.writeFileSync(F+"launcher.log","");
 await p.go("http://127.0.0.1:39830/"+env+"/"+second.i); await p.until("!!"+editor,20000);
 await p.until('document.body.innerText.includes("Boxa spí")',30000); console.log("sleeping banner shown");
 await p.shot("/tmp/s2.png");
 await p.js(editor+".focus()"); await p.type("RUNTOOL from the browser"); await p.wait(400);
 const runs=()=>q("select run_id,status,completed_at from orchestration_v2_projection_runs where thread_id=?",second.i);
 const before=runs().length;
 await p.key("Enter","Enter",13,0,"\r"); await p.key("Enter","Enter",13,0,"\r"); // a second Enter must not send twice
 let progress=false; for(let i=0;i<20;i++){progress||=await p.js('document.body.innerText.includes("Připravuji Boxu")');await p.wait(50);if(runs().length>before)break;}
 const t0=Date.now(); while(runs().length===before&&Date.now()-t0<30000)await p.wait(200);
 console.log("progress notice",progress,"launcher",fs.readFileSync(F+"launcher.log","utf8").trim(),"running",boxes()["boxa-second"].running);
 await p.wait(2500); console.log("approval asked in UI",await p.js('/approv|allow/i.test(document.body.innerText)')); await p.shot("/tmp/s3.png");
 const {connect,cli,finish}=require("/w/e2e/turn.cjs");
 const s=JSON.parse(cli(["auth","session","issue","--scope","orchestration:read","--scope","orchestration:operate","--label","e2e","--ttl","120s","--json"])); const c=await connect(s);
 console.log(JSON.stringify(await finish(c,second.i,before+1))); c.ws.close(); cli(["auth","session","revoke",s.sessionId]);
 await p.wait(2500);
 console.log("runs",runs().length-before,"user messages",q("select payload_json j from orchestration_v2_projection_messages where thread_id=? and role='user'",second.i).map(r=>JSON.parse(r.j).text));
 const now=q("select title,runtime_mode m,payload_json j from orchestration_v2_projection_threads where thread_id=?",second.i)[0]; console.log("title after",now.title,now.m,JSON.stringify(JSON.parse(now.j).modelSelection));
 console.log("composer empty",JSON.stringify(await p.js(editor+".innerText")),"banner gone",!(await p.js('document.body.innerText.includes("Boxa spí")')));
 await p.shot("/tmp/s4.png"); console.log(p.logs.slice(0,10)); p.close();
})().catch(e=>{console.error(e);process.exit(1)});
