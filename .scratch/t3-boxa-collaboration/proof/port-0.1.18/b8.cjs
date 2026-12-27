// Effort and mode chosen in the composer reach the model and survive a reload and the next turn.
setTimeout(()=>{console.log("TIMEOUT");process.exit(2)},45000).unref();
const page=require("./cdp.cjs"); const {q,wait}=require("./turn.cjs"); const fs=require("node:fs"); const E='document.querySelector("[contenteditable=true]")';
(async()=>{const p=await page(); const env=await p.js('fetch("/.well-known/t3/environment").then(r=>r.json()).then(x=>x.environmentId)');
const t=q("select thread_id i from orchestration_v2_projection_threads where title='E2E claudeAgent Boxa' and deleted_at is null")[0].i; const n=()=>q("select count(*) n from orchestration_v2_projection_runs where thread_id=?",t)[0].n;
const open=async()=>{await p.go("http://127.0.0.1:39830/"+env+"/"+t); await p.until("!!"+E,15000); await wait(1200)};
const send=async s=>{const b=n(); await p.js(E+".focus()"); await p.type(s); await wait(300); await p.key("Enter","Enter",13,0,"\r"); for(let i=0;i<80&&n()===b;i++)await wait(100); await wait(1800);
 const r=q("select runtime_mode m,payload_json j from orchestration_v2_projection_threads where thread_id=?",t)[0]; const a=fs.readFileSync(process.env.HOME+"/fake/api.log","utf8").trim().split("\n").map(JSON.parse).filter(x=>x.api==="claude"&&x.box==="boxa-sample"); console.log(s,"| stored",r.m,JSON.stringify(JSON.parse(r.j).modelSelection),"| model got",JSON.stringify(a[0]?.effort)); fs.writeFileSync(process.env.HOME+"/fake/api.log","");};
await open(); await p.click('[...document.querySelectorAll("button")].find(e=>/Sonnet/.test(e.getAttribute("aria-label")||""))'); await wait(700);
await p.click('[...document.querySelectorAll("[role=radio]")].find(e=>/^Extra High/.test(e.textContent.trim()))'); await wait(400); await p.key("Escape","Escape",27); await wait(300);
fs.writeFileSync(process.env.HOME+"/fake/api.log",""); await send("first"); await open(); console.log("after reload",await p.js('[...document.querySelectorAll("button")].map(e=>e.getAttribute("aria-label")||"").filter(x=>/Sonnet|Permissions/.test(x))')); await send("second"); process.exit(0)})().catch(e=>{console.log(e);process.exit(1)})
