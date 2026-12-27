const page=require("/w/e2e/cdp.cjs"); const {q,wait}=require("/w/e2e/turn.cjs"); const fs=require("node:fs"); const E='document.querySelector("[contenteditable=true]")';
(async()=>{const p=await page(); await p.go("http://127.0.0.1:39830/"); await p.until("!!"+E,20000); await wait(1500);
 await p.click('[...document.querySelectorAll("button,a")].find(e=>/start without a project/.test(e.textContent))'); await wait(1800);
 console.log("composer",await p.js('JSON.stringify([...document.querySelectorAll("[class*=composer] button")].map(e=>(e.getAttribute("aria-label")||"")+"|"+e.innerText.trim()).slice(0,8))'));
 const M='[...document.querySelectorAll("button")].find(e=>/HW|BS|Select|model/i.test(e.innerText)&&e.closest("form,[class*=composer]"))';
 await p.shot("/tmp/n1.png");
 const n=()=>q("select count(*) n from orchestration_v2_projection_runs")[0].n; const b=n();
 await p.js(E+".focus()"); await p.type("RUNTOOL no project"); await wait(400); await p.key("Enter","Enter",13,0,"\r"); await wait(3500);
 const r=q("select t.thread_id i,p.workspace_root r,t.runtime_mode m,t.payload_json j from orchestration_v2_projection_threads t join projection_projects p using(project_id) order by t.created_at desc limit 1")[0]; const j=JSON.parse(r.j);
 console.log("runs +"+(n()-b),r.r,r.m,j.worktreePath,JSON.stringify(j.modelSelection)); await p.shot("/tmp/n2.png");
 console.log(p.logs.slice(0,6)); p.close();})().catch(e=>{console.error(e);process.exit(1)})
