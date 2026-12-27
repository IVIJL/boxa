const page=require("/w/e2e/cdp.cjs"); const {q}=require("/w/e2e/turn.cjs"); const E='document.querySelector("[contenteditable=true]")';
(async()=>{const p=await page(); const env=await p.js('fetch("/.well-known/t3/environment").then(r=>r.json()).then(x=>x.environmentId)');
const row=i=>q("select runtime_mode m,payload_json j from orchestration_v2_projection_threads where thread_id=?",i)[0]; const n=i=>q("select count(*) n from orchestration_v2_projection_runs where thread_id=?",i)[0].n;
for(const title of process.argv.slice(2)){
 const t=q("select thread_id i from orchestration_v2_projection_threads where title=? and deleted_at is null",title)[0];
 await p.go("http://127.0.0.1:39830/"+env+"/"+t.i); await p.until("!!"+E,20000); await p.wait(1200);
 const B='[...document.querySelectorAll("button")].find(e=>/^Permissions/.test(e.getAttribute("aria-label")||""))';
 const shown=await p.js("("+B+")?.getAttribute('aria-label')||null"); let menu;
 if(shown){await p.click(B);await p.wait(700);menu=await p.js('JSON.stringify([...document.querySelectorAll("[role=menuitemradio],[role=option]")].map(e=>e.textContent.slice(0,40)))');await p.key("Escape","Escape",27);await p.wait(200);}
 const b=n(t.i); await p.js(E+".focus()"); await p.type("hello from UI"); await p.wait(400); await p.key("Enter","Enter",13,0,"\r"); const t0=Date.now(); while(n(t.i)===b&&Date.now()-t0<20000)await p.wait(100); await p.wait(1500);
 const r=row(t.i); console.log(title,"| shown",shown,"| menu",menu,"| runs +"+(n(t.i)-b),"| stored",r.m,JSON.stringify(JSON.parse(r.j).modelSelection));
}
console.log(p.logs.slice(0,5));p.close()})()
