const page=require("/w/e2e/cdp.cjs"); const {execFileSync:x}=require("node:child_process");
(async()=>{const p=await page(); const H=process.env.HOME;
 const link=x("python3",["-IB",H+"/.local/share/boxa/scripts/t3-host-lab/launch.py","--pair"],{encoding:"utf8"}).trim();
 await p.go(link); await p.until('location.port==="39830" && document.body.innerText.length>60',20000); await p.wait(2500);
 console.log(await p.js("location.pathname"), (await p.js("document.body.innerText")).slice(0,900));
 console.log(await p.js('[...document.scripts].map(s=>s.src||s.type).join(" ")'), await p.js('localStorage.getItem("t3code:client-settings:v1")'));
 await p.shot("/tmp/s1.png"); console.log(p.logs.slice(0,12)); p.close();
})().catch(e=>{console.error(e);process.exit(1)});
