const page=require("/w/e2e/cdp.cjs"); const fs=require("node:fs"); const {q}=require("/w/e2e/turn.cjs");
const F=process.env.HOME+"/fake/"; const boxes=()=>JSON.parse(fs.readFileSync(F+"boxes.json"));
const editor='document.querySelector("[contenteditable=true]")';
const btn=t=>`[...document.querySelectorAll("button,[role=button],[role=menuitemradio],[role=menuitem],[role=option]")].find(e=>e.innerText.trim()===${JSON.stringify(t)}||e.getAttribute("aria-label")===${JSON.stringify(t)})`;
const steps={
 async fail(p,env,thr){ // a failed wake keeps the draft and sends nothing
  const s=thr.find(t=>t.r.endsWith("/second")); const b=boxes(); b["boxa-second"].running=false; fs.writeFileSync(F+"boxes.json",JSON.stringify(b));
  fs.writeFileSync(F+"fail",""); const runs=()=>q("select count(*) n from orchestration_v2_projection_runs where thread_id=?",s.i)[0].n; const before=runs();
  await p.go("http://127.0.0.1:39830/"+env+"/"+s.i); await p.until("!!"+editor,20000); await p.until('document.body.innerText.includes("Boxa spí")',45000);
  await p.js(editor+".focus()"); await p.type("KEEP THIS DRAFT"); await p.wait(400); await p.key("Enter","Enter",13,0,"\r"); await p.wait(6000);
  console.log("failed wake: runs added",runs()-before,"draft",JSON.stringify(await p.js(editor+".innerText")),"message",(await p.js("document.body.innerText")).match(/[^\n]*(Akce|Boxa neběží|nezdařila)[^\n]*/g)); await p.shot("/tmp/f1.png");
  fs.unlinkSync(F+"fail"); await p.key("Enter","Enter",13,0,"\r"); const t0=Date.now(); while(runs()===before&&Date.now()-t0<20000)await p.wait(200); console.log("retry sends",runs()-before);
 },
 async term(p,env,thr){
  const t=thr.find(t=>t.title==="E2E claudeAgent Boxa"); await p.go("http://127.0.0.1:39830/"+env+"/"+t.i); await p.until("!!"+editor,20000); await p.wait(1200);
  console.log(await p.js('JSON.stringify([...document.querySelectorAll("button[aria-label]")].map(e=>e.getAttribute("aria-label")).filter(x=>/term|panel|editor/i.test(x)))'));
  await p.click('[...document.querySelectorAll("button[aria-label]")].find(e=>/terminal/i.test(e.getAttribute("aria-label")))');
  await p.wait(3500); await p.type("echo term-$BOX-$((40+2)) > /home/tester/fake/term.txt; echo shown-$BOX"); await p.key("Enter","Enter",13,0,"\r"); await p.wait(1500);
  console.log("terminal wrote",fs.existsSync(F+"term.txt")&&fs.readFileSync(F+"term.txt","utf8").trim()); await p.shot("/tmp/t1.png");
 },
 async panel(p){
  await p.click('[...document.querySelectorAll("button,a,[role=button]")].find(e=>/^Projekty/.test(e.innerText.trim()))'); await p.wait(2500); await p.shot("/tmp/p1.png");
  console.log("frames",await p.js('JSON.stringify([...document.querySelectorAll("iframe")].map(f=>[f.src,f.getBoundingClientRect().width]))'));
 }};
(async()=>{const p=await page(); const env=await p.js('fetch("/.well-known/t3/environment").then(r=>r.json()).then(x=>x.environmentId)');
 const thr=q("select t.thread_id i,p.workspace_root r,t.title from orchestration_v2_projection_threads t join projection_projects p using(project_id) where t.deleted_at is null");
 for(const s of process.argv.slice(2)){console.log("##",s);try{await steps[s](p,env,thr)}catch(e){console.log("ERR",e.message);await p.shot("/tmp/err.png")}}
 console.log(p.logs.slice(0,10)); p.close();})();
