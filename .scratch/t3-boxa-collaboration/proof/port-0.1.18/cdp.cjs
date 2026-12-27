const fs=require("node:fs"); const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function page(){
  const t=(await (await fetch("http://127.0.0.1:9222/json")).json()).find(x=>x.type==="page");
  const ws=new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
  let n=0; const p=new Map(); const logs=[]; const ctx=new Map();
  ws.onmessage=e=>{const m=JSON.parse(e.data); if(m.id){const f=p.get(m.id);p.delete(m.id);m.error?f[1](Error(m.error.message)):f[0](m.result);}
    else if(m.method==="Runtime.exceptionThrown")logs.push("EXC "+(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text).slice(0,400));
    else if(m.method==="Runtime.consoleAPICalled"&&["error","warning"].includes(m.params.type))logs.push(m.params.type+" "+m.params.args.map(a=>a.value||a.description).join(" ").slice(0,300));
    else if(m.method==="Page.javascriptDialogOpening"){logs.push("DIALOG "+m.params.message);send("Page.handleJavaScriptDialog",{accept:true});}
    else if(m.method==="Log.entryAdded")logs.push("log "+m.params.entry.level+" "+m.params.entry.text.slice(0,200)+" "+(m.params.entry.url||""));};
  const send=(method,params={})=>new Promise((a,b)=>{const id=++n;p.set(id,[a,b]);ws.send(JSON.stringify({id,method,params}))});
  for(const d of ["Runtime","Page","Log"])await send(d+".enable");
  const js=async s=>{const r=await send("Runtime.evaluate",{expression:s,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
  const go=u=>send("Page.navigate",{url:u});
  const until=async(s,ms=15000)=>{const t0=Date.now();for(;;){let v;try{v=await js(s)}catch{}if(v)return v;if(Date.now()-t0>ms)throw Error("timeout "+s.slice(0,120));await wait(150)}};
  const shot=async f=>fs.writeFileSync(f,Buffer.from((await send("Page.captureScreenshot",{format:"png"})).data,"base64"));
  const type=t=>send("Input.insertText",{text:t});
  const key=async(k,code,vk,mod=0,text)=>{for(const type of ["keyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:k,code,windowsVirtualKeyCode:vk,modifiers:mod,...(type==="keyDown"&&text?{text}:{})})};
  const click=async s=>{const b=await until(`(()=>{const e=${s};if(!e)return;e.scrollIntoView({block:"nearest"});const r=e.getBoundingClientRect();return r.width?[r.x+r.width/2,r.y+r.height/2]:0})()`);for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,x:b[0],y:b[1],button:"left",clickCount:1})};
  return {send,js,go,until,shot,type,key,click,logs,wait,close:()=>ws.close()};
}
module.exports=page;
