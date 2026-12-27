"use strict";
// Shared loopback RPC transport. No test turns, thread operations or uploads.
const {execFileSync}=require("node:child_process");
const {randomUUID}=require("node:crypto");
const {readFileSync}=require("node:fs");
const path=require("node:path");
const origin="http://127.0.0.1:39830";
const home=process.env.HOME, lab=home+"/.local/state/boxa/t3-host-lab";
// The one pin lives in t3.py. Another CLI would migrate or misread the live database.
const version=/^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$/m.exec(readFileSync(path.join(__dirname,"../t3.py"),"utf8"))[1];
const binary=(process.env.XDG_CACHE_HOME||home+"/.cache")+"/boxa/t3/"+version+"/t3";
// Call before cli(). After an update the previous server can still be running.
function check(descriptor,environment) {
  if(descriptor.environmentId!==environment)throw Error("unexpected environment");
  if(descriptor.serverVersion!==version)throw Error("Restart Lab to finish the T3 update");
}
function cli(args) {
  return execFileSync(binary,[...args,"--base-dir",lab+"/data"],{cwd:lab,encoding:"utf8",timeout:18000,stdio:["ignore","pipe","ignore"]});
}
function connect(session){
  return (async()=>{
    const r=await fetch(origin+"/api/auth/websocket-ticket/rpc",{method:"POST",headers:{Authorization:"Bearer "+session.token},redirect:"error",signal:AbortSignal.timeout(6000)});
    if(!r.ok)throw Error("ticket "+r.status);
    const ws=new WebSocket(origin.replace("http:","ws:")+"/ws?orchestrationProtocol=2&wsTicket="+encodeURIComponent((await r.json()).ticket));
    const pending=new Map();
    const events={};
    ws.onmessage=e=>{
      for(const row of [JSON.parse(e.data)].flat()){
        if(row._tag==="Ping")ws.send(JSON.stringify({_tag:"Pong"}));
        if(row._tag==="Chunk"){
          for(const item of row.values)events[item.kind]=(events[item.kind]||0)+1;
          ws.send(JSON.stringify({_tag:"Ack",requestId:row.requestId}));
        }
        if(row._tag==="Exit" && pending.has(row.requestId)){
          pending.get(row.requestId)(row.exit);
          pending.delete(row.requestId)
        }
      }
    };
    await new Promise((ok,fail)=>{ws.onopen=ok;ws.onerror=()=>fail(Error("connection error"))});
    const rpc=(tag,payload)=>new Promise((resolve,reject)=>{
      const id=randomUUID();
      const timer=setTimeout(()=>reject(Error("timeout "+tag)),tag.startsWith("agentSessions.")?85000:40000);
      pending.set(id,exit=>{
        clearTimeout(timer);
        if(exit._tag==="Success")resolve(exit.value);
        else reject(Error("RPC "+tag+" "+JSON.stringify(exit.cause).replace(/[A-Za-z0-9._=-]{30,}/g,"...").slice(0,480)));
      });
      ws.send(JSON.stringify({_tag:"Request",id,tag,payload,headers:[]}));
    });
    return {ws,rpc,events}
  })();
}
module.exports={connect,cli,check};
