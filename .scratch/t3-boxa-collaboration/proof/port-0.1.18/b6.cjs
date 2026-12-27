const page=require("/w/e2e/cdp.cjs"); const {q}=require("/w/e2e/turn.cjs"); const E='document.querySelector("[contenteditable=true]")';
const tabs='JSON.stringify([...document.querySelectorAll("[role=menuitemradio],[role=option],[role=menuitem],[role=radio],[data-slot*=item],[role=dialog] button,[data-popup-open] button")].map(e=>[e.getAttribute("role"),e.textContent.trim().slice(0,50),e.getAttribute("aria-checked"),e.getBoundingClientRect().width>0]))';
(async()=>{const p=await page(); const env=await p.js('fetch("/.well-known/t3/environment").then(r=>r.json()).then(x=>x.environmentId)');
const t=q("select thread_id i from orchestration_v2_projection_threads where title=? and deleted_at is null","E2E claudeAgent HOST")[0];
for(const pass of [1,2]){await p.go("http://127.0.0.1:39830/"+env+"/"+t.i); await p.until("!!"+E,20000); await p.wait(1500);
await p.click('[...document.querySelectorAll("button")].find(e=>e.getAttribute("aria-label")==="More composer controls")'); await p.wait(700); await p.click('[...document.querySelectorAll("button")].filter(e=>e.textContent.trim()==="Supervised").pop()'); await p.wait(700);
const O='[...document.querySelectorAll("[role=menuitemradio],[role=menuitem],[role=radio],[role=option],button")].filter(e=>/^(Supervised|Auto|Full access|Plan|Read)/.test(e.textContent.trim())&&e.getBoundingClientRect().width>0)';
console.log("offered",await p.js(O+'.map(e=>e.getAttribute("role")+":"+e.textContent.trim().slice(0,40))')); await p.shot("/tmp/m1.png");
console.log("labels",await p.js('JSON.stringify([...document.querySelectorAll("[role=radio],[role=option],[role=menuitemradio],button")].filter(e=>e.getBoundingClientRect().width>0&&!e.textContent.trim()&&/auto|superv|access/i.test(e.getAttribute("aria-label")||"")).map(e=>e.getAttribute("aria-label")))'));
const A='[...document.querySelectorAll("[role=radio],[role=option],[role=menuitemradio],button")].find(e=>e.getBoundingClientRect().width>0&&/^Auto(?!-)/.test(e.getAttribute("aria-label")||""))';
if(await p.js("!!"+A)){await p.click(A);await p.wait(500);await p.key("Escape","Escape",27);await p.wait(300);
 await p.js(E+".focus()");await p.type("auto turn");await p.wait(300);await p.key("Enter","Enter",13,0,"\r");await p.wait(2500);
 console.log("after Auto:",q("select runtime_mode m from orchestration_v2_projection_threads where thread_id=?",t.i)[0].m);}
if(pass===1)console.log("reload")}p.close()})()
