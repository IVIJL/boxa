"use strict";
// Drive the actual two-origin shortcut channel. No Chrome or Windows process.
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const read=name=>fs.readFileSync(path.join(__dirname,name),"utf8");
const app="http://127.0.0.1:39830", picker="http://127.0.0.1:39831";
const requests=[],notices=[],prompts=[],refreshes=[];
const codex="codex-p"+"a".repeat(20),claude="claudeAgent-p"+"a".repeat(20);
let releaseRefresh, providerError=false;
const refreshProviders=async request=>{
  refreshes.push(JSON.parse(JSON.stringify(request)));
  if (request.input.instanceId===claude) await new Promise(resolve=>releaseRefresh=resolve);
  return {_tag:providerError?"Failure":"Success"};
};
function providerStatus(){
  return host.boxaLab.useProviders({useSyncExternalStore:(_,read)=>read(),useMemo:f=>f()},
    "env","one",[{instanceId:claude,enabled:true,status:"error",models:[]}])[0];
}
let key,ready,receive,sleep=false,answer=false,delay,modal=false;
let startDelay,startReady=true;
const visibility=new Map();
const host={
  location:{origin:app,pathname:"/env/thread%3A1"},MessageChannel,
  setTimeout:(fn,ms)=>setTimeout(fn,ms).unref(),clearTimeout,setInterval(){},
  confirm(text){prompts.push(text);return answer;},
  addEventListener(type,fn){if(type==="message")ready=fn;if(type==="keydown")key=fn;},
  removeEventListener(){},
  postMessage(data,origin){assert.equal(origin,app);ready({origin:picker,source:frame,data});},
  document:{hidden:false,querySelector(){return modal;},
    addEventListener(type,fn,options){if(type==="visibilitychange")visibility.set(fn,!!options?.once);},
    createElement(){return {style:{},setAttribute(){},remove(){this.removed=true;},contentWindow:frame};},
    body:{append(element){
      if(element.src)vm.runInNewContext(read("bridge.js"),frame);
      else notices.push(element);
    }}}
};
host.top=host.window=host;
const frame={top:host,parent:host,addEventListener(_,fn){receive=fn;},
  localStorage:{getItem:()=>"test-session"},
  postMessage(data,origin,ports){
    assert.equal(origin,picker);
    receive({origin:app,source:host,data,ports});
  },
  async fetch(url,options){
    if (url==="/sleep") return {ok:true,json:async()=>({environment:"env",projects:[
      {id:"one",instances:[codex,claude,"claudeAgent-host","bad"],sleeping:false},
      {id:"other",instances:["codex-p"+"b".repeat(20)],sleeping:false}]})};
    assert.equal(url,"/control");
    assert.equal(options.headers["X-Boxa"],"test-session");
    const body=JSON.parse(options.body);
    requests.push(body);
    if(delay)await delay;
    if(body.step==="start")await startDelay;
    return {ok:true,json:async()=>body.step==="check" && sleep
      ? {sleeping:true,name:"signage",compose:true} : {ready:body.step!=="start" || startReady}};
  }};
frame.window=frame;
vm.runInNewContext(read("wake.js"),host);
const api=host.boxaLab;
function mount(id="thread:1",project="one",draft=null,enabled=true){
  let cleanup;
  api.useTerminal({useLayoutEffect:f=>cleanup=f()},enabled,"env",project,
    {environmentId:"env",projectId:project,id},draft,refreshProviders);
  return cleanup;
}
function press(change={}){
  let handled=false;
  key({isTrusted:true,ctrlKey:true,altKey:true,code:"KeyJ",preventDefault(){handled=true;},
    stopPropagation(){},...change});
  return handled;
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));
async function test(){
  assert.equal(press(),false);
  let unmount=mount();
  mount("other","bad",null,false);
  for (const change of [{altKey:false},{ctrlKey:false},{isTrusted:false},{shiftKey:true},
      {metaKey:true},{code:"KeyK"},{isComposing:true},{getModifierState:()=>true}])
    assert.equal(press(change),false);
  modal=true;assert.equal(press(),false);modal=false;
  assert.equal(press({repeat:true}),true);
  assert.equal(requests.length,0);
  assert.ok(press());assert.ok(press());
  await until(()=>requests.length===2,"external open");await settle();
  const base={action:"terminal",environment:"env",project:"one",thread:"thread:1",external:true};
  assert.deepEqual(requests.splice(0),[{...base,step:"check"},{...base,step:"open"}]);
  assert.equal(prompts.length,0);
  let opened=0;
  const internal=()=>api.embeddedTerminal({environmentId:"env",threadId:"thread:1"},()=>opened++);
  assert.equal(internal(),true);await until(()=>opened===1,"embedded open");
  assert.equal(opened,1);
  assert.deepEqual(requests.splice(0),[{...base,external:false,step:"check"}]);
  sleep=true;
  press();await until(()=>prompts.length===1,"cancelled start");
  assert.deepEqual(requests.splice(0).map(x=>x.step),["check"]);
  assert.match(prompts.at(-1),/signage.*\n.*Compose/);
  assert.deepEqual(refreshes,[]);
  answer=true;
  press();await until(()=>requests.length===3 && refreshes.length===2 && notices.at(-1)?.removed,"external cold start");
  assert.deepEqual(requests.splice(0).map(x=>x.step),["check","start","open"]);
  assert.deepEqual(refreshes.splice(0),[codex,claude].map(instanceId=>({
    environmentId:"env",input:{instanceId,fresh:true,refreshModels:true}
  })));
  assert.equal(providerStatus().status,"warning");
  releaseRefresh();await until(()=>providerStatus().status==="error","refresh result");
  assert.equal(providerStatus().status,"error","do not hide a genuine CLI error");
  providerError=true;
  internal();await until(()=>opened===2 && refreshes.length===2,"embedded cold start");
  assert.equal(opened,2,"terminal must not wait on CLI refresh");
  assert.equal(refreshes.splice(0).length,2);
  releaseRefresh();await until(()=>providerStatus().status==="error","refresh result");
  assert.equal(providerStatus().status,"error");
  assert.deepEqual(requests.splice(0).map(x=>x.step),["check","start"]);
  sleep=false;
  await testCommand();
  await testHidden();
  let release;
  delay=new Promise(r=>release=r);
  press();await until(()=>requests.length===1,"check before navigation");
  host.location.pathname="/env/thread2";
  assert.equal(press(),false);
  unmount();
  unmount=mount("thread2","two");
  release();delay=null;await settle();
  assert.deepEqual(requests.splice(0).map(x=>x.step),["check"]);
  press();await until(()=>requests.length===2,"external open");await settle();
  assert.deepEqual(requests.splice(0).map(x=>x.project),["two","two"]);
  unmount();
  host.location.pathname="/draft/d1";
  unmount=mount("new","two","d1");
  press();await until(()=>requests.length===2,"external open");await settle();
  assert.deepEqual(requests.map(x=>x.thread),[null,null]);
  unmount();
  assert.equal(notices.length,2);
  assert.ok(notices.every(n=>n.removed && /Spouštím Boxu/.test(n.textContent)));
  console.log("Terminal routing, provider refresh, ZLE prompt, cancellation and navigation OK");
}
async function testCommand(){
  const ref={threadId:"thread:1",environmentId:"env"};
  const term={...ref,terminalId:"main",pid:123,status:"running",sessionGeneration:"gen",history:""};
  const view=api.commandView(ref,"one");
  assert.ok(view);
  assert.equal(api.commandView(ref,"two"),undefined);
  assert.equal(api.commandView({...ref,environmentId:"elsewhere"},"one"),undefined);
  const target={environmentId:"env",input:{threadId:ref.threadId,terminalId:term.terminalId}};
  assert.ok(await api.prepareCommand(view));
  assert.deepEqual(requests.splice(0).map(body=>[body.step,body.external]),[["check",false]]);
  let change,subscribed=0;
  const registry={
    subscribe(atom,cb){assert.equal(atom,42);subscribed++;change=cb;return ()=>subscribed--;},
    get(){return {_tag:"Initial"};}
  };
  const observe=key=>{assert.deepEqual(JSON.parse(JSON.stringify(key)),target);return 42;};
  const notify=(chunks,overrides)=>change({_tag:"Success",value:{...term,version:1,
    output:{chunks:chunks.map(data=>({data}))},...overrides}});
  let writes=0;
  const send=async()=>{
    if(await api.waitForPrompt(view,term,registry,observe)) writes++;
  };
  const inherited=api.waitForPrompt(view,{...term,history:"\x1b[?2004h\x1b[?1;1049;2004l"},registry,observe);
  assert.equal(subscribed,1);
  notify(["\x1b[?2004h"]);
  assert.ok(await inherited);
  const pending=send();
  setHidden(true);
  notify(["profile loaded\r\n"]);
  await settle();
  assert.equal(writes,0);
  notify(["\x1b[?20","04h"]);
  await pending;
  setHidden(false);
  assert.equal(writes,1,"hiding a window during ZLE startup must not cancel the write");
  assert.equal(subscribed,0);
  assert.ok(await api.waitForPrompt(view,{...term,history:"\x1b[?2004h"},registry,observe));
  assert.equal(subscribed,0);
  for(const cancelled of [{pid:456},{status:"exited"},{sessionGeneration:"other"}]){
    const p=send();
    notify(["\x1b[?2004h"],cancelled);
    await p;
    assert.equal(writes,1);
    assert.equal(subscribed,0);
  }
  const moving=send();
  host.location.pathname="/env/other";
  notify(["\x1b[?2004h"]);
  await moving;
  assert.equal(writes,1);
  assert.equal(subscribed,0);
  host.location.pathname="/env/thread%3A1";
  assert.deepEqual(refreshes,[]);
}
function setHidden(value){
  host.document.hidden=value;
  for(const [fn,once] of [...visibility]){
    if(once)visibility.delete(fn);
    fn({type:"visibilitychange"});
  }
}
async function until(check,what){
  const end=Date.now()+5000;
  while(!check()){
    assert.ok(Date.now()<end,"timed out: "+what);
    await new Promise(resolve=>setImmediate(resolve));
  }
}
async function testHidden(){
  const ref={threadId:"thread:1",environmentId:"env"};
  const view=api.commandView(ref,"one");
  const before=notices.length;
  const steps=()=>requests.splice(0).map(x=>x.step);
  let release;
  const hold=()=>{setHidden(false);startDelay=new Promise(resolve=>release=resolve);};
  const minimize=async()=>{
    await until(()=>requests.some(x=>x.step==="start"),"confirmed start");
    setHidden(true);
  };
  const refreshed=async()=>{
    await until(()=>refreshes.length===2,"provider refresh");
    refreshes.length=0;
    releaseRefresh();
    await until(()=>providerStatus().status==="error","finished refresh");
  };
  sleep=true;
  try {
    setHidden(true);
    assert.equal(press(),false,"ignore the shortcut in a hidden window");
    assert.equal(requests.length,0);
    // The external terminal still opens after minimizing.
    hold();
    assert.ok(press());
    await minimize();
    release();
    await until(()=>requests.some(x=>x.step==="open") && notices.at(-1).removed,"external open");
    assert.deepEqual(steps(),["check","start","open"]);
    await refreshed();
    // So does the chat command, including its wait for the prompt.
    hold();
    let run=api.prepareCommand(view);
    await minimize();
    release();
    assert.ok(await run);
    assert.deepEqual(steps(),["check","start"]);
    await refreshed();
    // Real navigation still cancels.
    hold();
    run=api.prepareCommand(view);
    await minimize();
    host.location.pathname="/env/other";
    release();
    assert.ok(!await run);
    assert.deepEqual(steps(),["check","start"]);
    host.location.pathname="/env/thread%3A1";
    await refreshed();
    // A failed start is reported once the user returns.
    startReady=false;
    hold();
    run=api.prepareCommand(view);
    await minimize();
    release();
    assert.ok(!await run);
    assert.deepEqual(steps(),["check","start"]);
    const count=notices.length;
    assert.ok(notices.at(-1).removed);
    setHidden(true);
    assert.equal(notices.length,count,"defer the error while hidden");
    setHidden(false);
    assert.equal(notices.length,count+1);
    assert.ok(!notices.at(-1).removed);
    assert.ok(notices.at(-1).textContent);
    assert.doesNotMatch(notices.at(-1).textContent,/Spouštím Boxu/);
    setHidden(false);
    assert.equal(notices.length,count+1,"show the deferred error once");
    assert.deepEqual(refreshes,[]);
  } finally {
    release?.();
    startDelay=undefined;
    startReady=true;
    sleep=false;
    host.document.hidden=false;
    host.location.pathname="/env/thread%3A1";
    notices.length=before;
  }
}
test().catch(error=>{console.error(error);process.exitCode=1;});
