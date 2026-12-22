// Test the exact JS injected into the pinned module, without a browser or model call.
"use strict";
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const read = f=>fs.readFileSync(path.join(__dirname,f),"utf8");
const app = "http://127.0.0.1:39830";
const picker = "http://127.0.0.1:39831";
const codex = "codex-p"+"a".repeat(20);
const claude = "claudeAgent-p"+"a".repeat(20);
const env="env",project="project";
const requests=[], banners=[];
let slow=false, missing=false, unavailable=false;
let fail=false, sleeping=true;
let bridgeListener, onInput;
const settingsKey="t3code:client-settings:v1";
const storage=new Map([[settingsKey,JSON.stringify({theme:"test",threadDetailsItems:{servers:false}})]]);
const host={location:{origin:app},MessageChannel,setTimeout,clearTimeout,setInterval(){},
  localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)},
  addEventListener(type,fn){if(type==="message")bridgeListener=fn;},
  removeEventListener(type){if(type==="message")bridgeListener=null;},
  postMessage(data,origin){assert.equal(origin,app);assert.equal(data,"boxa.bridge.ready");},
  document:{addEventListener(type,fn){if(type==="input")onInput=fn;},body:{append(el){
    if(el.textContent) banners.push(el);
    if(el.src){
      for (const origin of ["https://other.invalid",picker]){
        assert.ok(bridgeListener);
        bridgeListener({data:"boxa.bridge.ready",origin,source:el.contentWindow});
      }
      assert.equal(bridgeListener,null);
    }
  }},
    createElement:()=>({remove(){this.removed=true;},style:{},setAttribute(){},contentWindow:{
      postMessage(data,origin,ports){
        assert.equal(origin,picker);
        listener({source:host,origin:app,data,ports});
      }
    }})}};
host.window=host.top=host;
let listener;
const frame={parent:host,top:host,localStorage:{getItem:key=>key==="boxa.lab.session"?"secret":null},
  addEventListener:(_,fn)=>listener=fn,fetch:async(url,params)=>{
    assert.equal(params.credentials,"same-origin");
    assert.equal(params.headers["X-Boxa"],frame.localStorage.getItem("boxa.lab.session") || "t3-browser");
    const body=JSON.parse(params.body);
    requests.push({url,body});
    if (url==="/sleep") return {ok:!unavailable,json:async()=>({environment:env,
      projects:missing ? [] : [{id:project,sleeping,instances:[codex,claude]}]})};
    assert.equal(url,"/wake");
    // Slow enough to cross the progress delay even for an already running Boxa.
    if(slow) await new Promise(resolve=>setTimeout(resolve,700));
    const started=sleeping;
    if(!fail) sleeping=false;
    return {ok:!fail,json:async()=>fail?{error:"Failed safely"}:{ready:true,started}};
  }};
frame.window=frame;
vm.runInNewContext(read("bridge.js"),frame);
const defaults={boxaRuntimeMode:"full-access",showBranch:true,showUsageLimits:true,
  showContextWindow:true,showRemaining:true,keepComposerContext:true,claudeContextDisplayLimit:400000};
const script=read("wake.js").replace("/*LAB_DEFAULTS*/{}",JSON.stringify(defaults));
vm.runInNewContext(script,host);
const gate=read("web_hooks.py").split('GATE = r"""')[1].split('"""')[0];
const send=vm.runInNewContext('(async input=>{'+
 'const {Et,ft,n,r,f,c,nt,$e,pn,ln,K,A,Oe,Bt,C,boxaAuto}=input,rt={current:0},cn=()=>true;'+
 gate+'return "dispatched";})',host);
function state(instanceId=codex){
 const selection={instanceId,model:"test"};
 const input={Et:selection,C:"approval-required",ft:null,n:env,r:"thread",f:{id:project},c:{projectId:project},nt:{current:false},
  $e:()=>true,pn:()=>false,ln:()=>true,K:null,A:{current:{getSendContext:()=>({selectedModelSelection:selection})}},
  Oe:(_,message)=>input.error=message,Bt:"thread"};
 return input;
}
// Minimal hook slots for the mounted ChatView. No browser, accounts or model calls.
function mountedComposer(hook){
 let deps,scope,selected=null,cleanup;
 const React={
   useMemo(make,next){
     if (!deps || next.some((v,i)=>!Object.is(v,deps[i]))) { deps=next; scope=make(); }
     return scope;
   },
   useState:()=>[selected,v=>{selected=v;}],
   useSyncExternalStore:(_,read)=>read(),
   useLayoutEffect:effect=>{cleanup?.();cleanup=effect();},
   useCallback:fn=>fn,
 };
 return (id,{e=env,p=project,thread="thread",multi=null,supported}={})=>{
   const choice=hook.useHostChoice(React,e,p,thread,id,multi,supported);
   const current=hook.mode(e,p,id,multi,"auto","auto","auto",choice.auto);
   return {...choice,current,unmount:()=>cleanup?.(),
     input:Object.assign(state(id),{C:current,ft:multi,n:e,r:thread,f:{id:p},boxaAuto:choice.auto})};
 };
}
async function hostPermissions(hook,React){
 const supervised="approval-required";
 for (const id of ["codex-host","claudeAgent-host"]) {
   const other=id==="codex-host"?"claudeAgent-host":"codex-host";
   for(const stored of ["auto","full-access","auto-accept-edits",null])
     assert.equal(hook.mode(env,project,id,null,stored,stored,stored),supervised);
   for(const [supported,expected] of [
     [undefined,[supervised,"auto"]],[[],[supervised,"auto"]],
     [[supervised,"full-access"],[supervised]],
     [[supervised,"auto","full-access","auto-accept-edits"],[supervised,"auto"]]
   ]){
     const provider=Object.freeze({instanceId:id,supportedRuntimeModes:supported});
     const [filtered]=hook.useProviders(React,env,project,[provider]);
     assert.deepEqual([...filtered.supportedRuntimeModes],expected);
   }
   const render=mountedComposer(hook);
   assert.equal(render(id).current,supervised);
   render(id).choose("auto");
   const active=render(id);
   assert.equal(active.current,"auto");
   assert.equal(await send(active.input),"dispatched");
   assert.equal(render(id).current,"auto");
   // The user visits another thread while the first turn finishes. T3 can
   // discard the original panel and return via a fresh ChatView.
   active.unmount();
   assert.equal(mountedComposer(hook)(id,{thread:"other"}).current,supervised);
   const back=mountedComposer(hook);
   assert.equal(back(id).current,"auto","returning after a turn lost the explicit HOST choice");
   for (let turn=0;turn<3;turn++){
     assert.equal(back(null).current,supervised);
     assert.equal(await send(back(id).input),"dispatched");
     assert.equal(back(id).current,"auto");
   }
   for (const change of [{r:"other"},{n:"remote"},{f:{id:"other"}},{c:{projectId:"other"}}])
     assert.equal(await send({...back(id).input,...change}),undefined);
   // Reloading the Lab must not infer Auto from history or browser storage.
   const fresh={...host};
   delete fresh.boxaLab;
   fresh.top=fresh.window=fresh;
   vm.runInNewContext(script,fresh);
   assert.equal(mountedComposer(fresh.boxaLab)(id).current,supervised);
   const stale=back(id).input;
   back(id).choose(supervised);
   assert.equal(await send(stale),undefined);
   active.choose("auto");
   assert.equal(render(id).current,supervised);
   for(const invalid of ["full-access","auto-accept-edits","unknown"]){
     render(id).choose(invalid);
     assert.equal(render(id).current,supervised);
     const blocked=Object.assign(state(id),{C:invalid,boxaAuto:id});
     assert.equal(await send(blocked),undefined);
     assert.ok(blocked.error);
     assert.equal(blocked.nt.current,false);
   }
   for (const mismatch of [{boxaAuto:other},{boxaAuto:null},{ft:[]},{ft:[{instanceId:id},{instanceId:other}]}]){
     assert.equal(await send(Object.assign(state(id),{C:"auto",boxaAuto:id},mismatch)),undefined);
   }
   for(const [target,changes] of [[other,{}],[claude,{}],[codex,{}],[id,{e:"remote"}],
     [id,{p:"other"}],[id,{multi:[{instanceId:id},{instanceId:other}]}],
     [id,{supported:[supervised]}]]){
     const prior=render(id);
     prior.choose("auto");
     assert.equal(render(id).current,"auto");
     const switched=render(target,changes);
     assert.equal(switched.auto,null);
     if (target===id || target===other) assert.equal(switched.current,supervised);
     assert.equal(render(id).current,supervised);
     prior.choose("auto");
     assert.equal(render(id).current,supervised);
   }
 }
}
async function test(){
 const port={postMessage(){throw Error("untrusted response")}};
 for(const x of [{source:{},origin:app},{source:host,origin:"https://other.invalid"}])
   await listener({...x,data:{action:"wake"},ports:[port]});
 await listener({source:host,origin:app,data:{action:"stopAll"},ports:[port]});
 assert.equal(requests.length,0);
 const hook=host.boxaLab;
 const usage=Object.freeze({usedTokens:200000,maxTokens:1000000,usedPercentage:20,autoCompactThreshold:367000});
 for(const [tokens,tone,pct] of [[149999,"boxaGreen",37],[150000,"warning",37],[200000,"warning",50],
     [319999,"warning",79],[320000,"error",80],[408000,"error",100]]){
   const view=hook.displayContext(claude,{...usage,usedTokens:tokens});
   assert.equal(view.boxaTone,tone);
   assert.equal(view.usedPercentage,pct);
   assert.equal(view.usedTokens,tokens);
   assert.equal(view.maxTokens,400000);
   assert.equal(view.boxaWindow,1000000);
   assert.equal(view.autoCompactThreshold,367000);
 }
 assert.equal(hook.displayContext("claudeAgent-host",{...usage,maxTokens:200000}).maxTokens,200000);
 assert.equal(hook.displayContext(codex,usage),usage);
 assert.equal(hook.displayContext("other",usage),usage);
 assert.equal(hook.displayContext(claude,null),null);
 const now=Date.now();
 const timed={...usage,updatedAt:new Date(now).toISOString()};
 const cache=live=>hook.displayContext(claude,timed,live).boxaCache;
 assert.equal(cache({promptCacheTtlMs:300000}).expires,now+300000);
 assert.equal(cache({promptCacheTtlMs:3600000}).expires,now+3600000);
 assert.equal(cache({}).expires,now+3600000);
 assert.equal(cache({updatedAt:new Date(now-1).toISOString(),promptCacheTtlMs:300000}).expires,now+3600000);
 assert.equal(cache({promptCacheExpiresAt:new Date(now+123000).toISOString()}).expires,now+123000);
 assert.equal(hook.displayContext(codex,timed).boxaCache,undefined);
 assert.equal(hook.displayContext(claude,usage).boxaCache,undefined);
 const row=ms=>hook.CacheStatus({React:{useState:()=>[],useEffect(){}},jsx:(_,props)=>props,
   cache:{expires:now+ms,source:"test"}}).children[1];
 assert.match(row(3600000).className,/success/);
 assert.match(row(300000).className,/warning/);
 assert.match(row(300000).children,/5 min/);
 assert.match(row(-120000).className,/error/);
 assert.match(row(-120000).children,/Vypršela před 2 min/);
 const disabled={...host};
 delete disabled.boxaLab;
 disabled.top=disabled.window=disabled;
 vm.runInNewContext(script.replace('"claudeContextDisplayLimit":400000','"claudeContextDisplayLimit":0'),disabled);
 assert.equal(disabled.boxaLab.displayContext(claude,usage),usage);
 const prefs=JSON.parse(storage.get(settingsKey));
 assert.deepEqual(prefs.threadDetailsItems,{servers:false,usage:true,branch:true,context:true});
 assert.equal(prefs.theme,"test");
 assert.equal(prefs.persistComposerContextStrip,true);
 assert.equal(prefs.usageLimitsShowUsed,false);
 assert.equal(hook.mode(env,project,codex,null,null,"full-access"),"approval-required");
 let stop;
 await new Promise(resolve=>{stop=(() => {
  const React={useSyncExternalStore(subscribe,get){stop=subscribe(resolve);return get()},useMemo:f=>f()};
  hook.useProviders(React,env,project,[]);
  return stop;
 })()});
 const React={useSyncExternalStore:(_,get)=>get(),useMemo:f=>f()};
 await hostPermissions(hook,React);
 // Explicit host preference, same pinned browser script and send gate.
 const overrides=new Map();
 const enabled={...host,sessionStorage:{getItem:k=>overrides.get(k),
   setItem:(k,v)=>overrides.set(k,v),removeItem:k=>overrides.delete(k)}};
 delete enabled.boxaLab;
 enabled.top=enabled.window=enabled;
 vm.runInNewContext(read("wake.js").replace("/*LAB_DEFAULTS*/{}",JSON.stringify(
   {...defaults,hostComposerMode:"auto"})),enabled);
 const local=enabled.boxaLab;
 const submit=vm.runInNewContext('(async input=>{'+
   'const {Et,ft,n,r,f,c,nt,$e,pn,ln,K,A,Oe,Bt,C,boxaAuto}=input,rt={current:0},cn=()=>true;'+
   gate+'return "dispatched";})',enabled);
 const pending=mountedComposer(local);
 assert.equal(pending("codex-host").current,"approval-required");
 let unlisten;
 await new Promise(resolve=>local.useProviders({useSyncExternalStore(sub,get){
   unlisten=sub(resolve);return get()},useMemo:f=>f()},env,project,[]));
 unlisten();
 for(const id of ["codex-host","claudeAgent-host"]){
   const render=mountedComposer(local);
   const get=(changes={})=>render(id,{thread:id,...changes});
   const first=get();
   assert.equal(first.current,"auto");
   // The picker can lose a route after rendering, before the next poll.
   for (const reason of ["removed","offline"]) {
     missing=reason==="removed";
     unavailable=reason==="offline";
     assert.equal(await submit(first.input),undefined);
     assert.equal(first.input.nt.current,false);
     assert.deepEqual(requests.at(-1),{url:"/sleep",body:{}});
     missing=unavailable=false;
   }
   assert.equal(await submit(first.input),"dispatched");
   const waiting=submit(first.input);
   first.unmount();
   assert.equal(await waiting,undefined,"a remount during validation must cancel the send");
   get();
   assert.equal(await submit({...first.input,C:"full-access"}),undefined);
   for(const edits of [{r:"stale"},{n:"elsewhere"},{c:{projectId:"unrelated"}},{ft:[]}]){
     assert.equal(await submit({...first.input,...edits}),undefined);
   }
   assert.equal(await submit({...first.input,boxaAuto:{...first.auto}}),undefined);
   first.choose("approval-required");
   assert.deepEqual([...overrides.values()],["1"]);
   assert.equal(await submit(first.input),undefined);
   assert.equal(get().current,"approval-required");
   assert.equal(mountedComposer(local)(id,{thread:id}).current,"approval-required");
   get().choose("auto");
   assert.equal(overrides.size,0);
   assert.equal(await submit(get().input),"dispatched");
   assert.equal(get({e:"remote"}).current,"approval-required");
   assert.equal(get({p:"unknown"}).current,"approval-required");
   assert.equal(get({multi:[id]}).current,"approval-required");
   assert.equal(get({supported:["approval-required"]}).current,"approval-required");
   assert.equal(get({thread:id+"-new"}).current,"auto");
 }

 const original=[{instanceId:codex,status:"error",enabled:true,models:[{}],message:"Codex probe failed"}];
 const projected=hook.useProviders(React,env,project,original);
 assert.equal(projected[0].boxaSleeping,true);
 assert.deepEqual(requests[0],{url:"/sleep",body:{preheat:true}});
 const sent=requests.length;
 onInput({data:"private draft"});
 assert.equal(requests.length,sent,"typing must not cause another immediate request");
 await hook.refresh();
 assert.deepEqual(requests.at(-1),{url:"/sleep",body:{}});
 for (const id of [codex,claude]) {
   const mode=(e,p,draft,multi=null)=>hook.mode(e,p,id,multi,draft,"approval-required");
   assert.equal(mode(env,project,null),"full-access");
   assert.equal(mode(env,project,"approval-required"),"approval-required");
   assert.equal(mode("remote",project,null),"approval-required");
   assert.equal(mode(env,"other",null),"approval-required");
   assert.equal(mode(env,project,"full-access",[id,"codex-host"]),"approval-required");
 }
 assert.equal(projected[0].status,"warning");
 assert.equal(hook.useProviders(React,"remote",project,original),original);
 assert.equal(hook.useProviders(React,env,"different",original),original);
 assert.equal(requests.filter(x=>x.url==="/wake").length,0);
 stop();
 for(const id of ["codex-host","claudeAgent-host","unrelated"]){
   assert.equal(await send(state(id)),"dispatched");
 }
 const wrong=state(); wrong.c.projectId="other";
 assert.equal(await send(wrong),undefined);
 assert.equal(requests.filter(x=>x.url==="/wake").length,0);
 slow=true;
 for(const id of [codex,claude]){
   assert.equal(await send(state(id)),"dispatched");
   assert.deepEqual(requests.at(-1),{url:"/wake",body:{environment:env,project,instance:id,model:"test"}});
   assert.equal(banners.length,1,"Only the first (cold) send should show progress");
   assert.equal(banners[0].removed,true);
 }
 slow=false;
 assert.equal(requests.filter(x=>x.url==="/wake").length,2,"Both sends must still check the route");
 frame.localStorage.getItem=()=>null;
 assert.equal(await send(state(claude)),"dispatched");
 assert.equal(hook.useProviders(React,env,project,original),original);
 assert.equal(original[0].message,"Codex probe failed");
 for (const changes of [{pn:()=>true},{ln:()=>false},{$e:()=>false},
    {A:{current:{getSendContext:()=>({selectedModelSelection:{instanceId:"codex-host"}})}}}]){
   const input=Object.assign(state(),changes);
   assert.equal(await send(input),undefined);
   assert.equal(input.nt.current,false);
   assert.ok(input.error);
 }
 fail=true;
 const failed=state();
 assert.equal(await send(failed),undefined);
 assert.equal(failed.nt.current,false);
 assert.equal(failed.error,"Failed safely");
 console.log("Send gate, origin, route, draft, permissions, model, errors and explicit HOST Auto OK");
}
test().catch(e=>{console.error(e);process.exitCode=1;});
