"use strict";
// Run the patched functions of the real compiled client. Called by
// test_client.py with the module built from the pinned release. Their other
// module names are stubs, so no browser, server, account or model is involved.
const assert=require("node:assert/strict");
const text=require("node:fs").readFileSync(process.argv[2],"utf8");
const codex="codex-p"+"a".repeat(20), host="codex-host";
const nothing=()=>undefined;

function cut(name) {
  const start=text.indexOf("function "+name+"(");
  assert.ok(start>=0 && text.indexOf("function "+name+"(",start+1)<0,name+" is not unique");
  const end=text.indexOf("}function ",start)+1;
  return text.slice(start,end);
}
function load(name,known) {
  const scope=new Proxy(known,{
    has:(_,key)=>typeof key==="string" && !(key in globalThis && !(key in known)),
    get:(_,key)=>key===Symbol.unscopables?undefined:key in known?known[key]:nothing
  });
  const source=cut(name);
  const params=source.slice(source.indexOf("(")+1,source.indexOf(")")).split(",");
  const run=new Function("scope","with(scope){return("+source+")}")(scope);
  return values=>{
    for (const key of Object.keys(values)) assert.ok(params.includes(key),name+" has no "+key);
    return run(...params.map(key=>key in values?values[key]:nothing));
  };
}

// The compiled send handler. Order matters: the gate precedes the draft.
async function send({instance=codex,mode="full-access",lab,edit}={}) {
  const events=[], draft={}, model={instanceId:instance,model:"test"};
  const lists=()=>({images:[],files:[],terminalContexts:[],previewAnnotations:[],reviewComments:[],
    threadContexts:[],environmentContexts:[]});
  const context={...lists(),providerAvailable:true,multipleModelSelections:null,shownPendingApprovalIds:[],
    selectedModelSelection:model,selectedModel:"test",selectedProvider:"codex"};
  const route={current:"key"}, flight={current:false};
  let reads=0;
  globalThis.boxaLab=lab;
  const make=load("KT",{
    X:x=>x, K:()=>true, gs:()=>0, RT:()=>false, it:()=>false, yn:()=>false, fa:()=>null, Mu:()=>null,
    $e:()=>[], LT:x=>x, Xs:()=>!!edit?.draft, Bo:()=>null, Wi:()=>false, fg:()=>false, ys:()=>"id",
    Pa:{getState:()=>({getComposerDraft:()=>draft})}, FT:()=>({serverConfig:{environment:{capabilities:{}}}}),
    H1:({prompt})=>({trimmedPrompt:prompt,sendableTerminalContexts:[],expiredTerminalContextCount:0,hasSendableContent:true}),
    vg:x=>({...lists(),attachments:[],messageText:x.prompt,draftText:x.prompt}),
    S2:({images,previewAnnotations})=>({images,previewAnnotations}), A2:()=>({baseBranchForWorktree:null}), d_:x=>x.text, IT:()=>({fileBlockReason:null,supportsAttachmentUploads:false}),
    uf:()=>[], H0:()=>[], Ip:async()=>[], dy:()=>[], T4:x=>x, uo:{add(){}},
    Ia:async run=>({_tag:"Success",value:await run()}),
  });
  const handler=make({
    e:{current:"hello"}, t:{isEditing:false}, n:null, r:[], i:false, a:null, o:"draft", l:x=>x,
    d:{current:{getSendContext:()=>edit?.model&&reads++?{...context,selectedModelSelection:{...model,model:"other"}}:context,
      validateProviderInput:()=>true,hasPendingAttachments:()=>false}},
    p:null, f:undefined, m:"env", h:{id:"thread",projectId:"one",environmentId:"env"}, _:{}, v:false, y:true, b:false,
    x:()=>null, w:{current:new Set()}, E:"key", D:false, k:flight, A:false, P:false, z:route, ee:{current:[]},
    q:{current:0}, V:false, H:true, U:null, W:false, te:false, G:{id:"one",workspaceRoot:"/one"}, ne:true,
    re:"local", oe:false, de:"ready", pe:[], je:nothing, Ae:mode, Te:{track(){},release(){}}, Pe:false, Fe:null,
    I:(_,message)=>{if(message)events.push(["error",message]);},
    L:()=>events.push(["draft cleared"]),
    Me:async request=>{events.push(["turn",request.input.runtimeMode,request.input.modelSelection.instanceId]);
      return {_tag:"Success"};},
    boxaAuto:edit?.auto,
  });
  const sent=handler();
  if (edit?.leave) route.current="other";
  await sent;
  delete globalThis.boxaLab;
  return {events,flight:flight.current};
}

async function gate() {
  const waited=[];
  const lab=(over={})=>({unsafeMode:()=>false,beforeSend:async(...args)=>{waited.push(args);},...over});
  const ok=await send({lab:lab()});
  assert.deepEqual(waited,[["env","one","one",codex,"test"]]);
  assert.deepEqual(ok,{events:[["draft cleared"],["turn","full-access",codex]],flight:false});
  // Neither the draft nor a turn may move after any refusal.
  const refused=[
    {}, {lab:lab({unsafeMode:()=>true})},
    {lab:lab({beforeSend:async()=>{throw Error("asleep");}})},
    {lab:lab(),edit:{draft:true}}, {lab:lab(),edit:{model:true}}, {lab:lab(),edit:{leave:true}},
  ];
  for (const options of refused) {
    const result=await send(options);
    assert.equal(result.flight,false);
    assert.deepEqual(result.events.map(x=>x[0]),["error"]);
  }
  // The permission check receives the value bound by the compiled hook.
  const auto={automatic:true}, seen=[];
  const route=async()=>{seen.push("route");};
  const watched=lab({unsafeMode:(...args)=>{seen.push(args);return false;},checkHostDefault:route});
  assert.deepEqual((await send({instance:host,mode:"auto",lab:watched,edit:{auto}})).events.at(-1),["turn","auto",host]);
  const expected=[host,"auto",null,auto,"key","env","one","one"];
  assert.deepEqual(seen,[expected,"route",expected]);
  assert.equal(seen[0][3],auto);
}

async function commands() {
  const view={}, calls=[];
  let allowed=true, current=view, prompt=true;
  const observe=()=>{}, registry={};
  const lab={
    commandView:(ref,project)=>{assert.deepEqual([ref.threadId,project],["thread","one"]);return current;},
    prepareCommand:async()=>{calls.push("prepare");return true;},
    waitForPrompt:async(v,term,store,watch)=>{
      assert.deepEqual([v===view,term,store===registry,watch===observe],[true,"opened",true,true]);
      calls.push("prompt");return prompt;}
  };
  const run=load("Qw",{K:()=>false,_l:registry,boxaTerminal:{observe},Mw:nothing})({
    e:()=>allowed, t:"thread", n:{id:"one",workspaceRoot:"/one"}, r:{worktreePath:null}, o:true, l:[], u:[], d:[],
    a:null, c:{terminalIds:[]}, f:{environmentId:"env",threadId:"thread"}, s:"env",
    m:{launchTerminal(){calls.push("launch");return {terminalId:"t",result:Promise.resolve({_tag:"Success",value:"opened"})};},
      writeToTerminal:async(id,data)=>{calls.push(["write",id,data]);}},
    _:(id,message)=>calls.push(["error",id,!!message]),
  });
  const script={id:"chat-code-block",command:"ls"}, options={shellHistory:"preserve"};
  const trial=async(item=script)=>{calls.length=0;await run(item,options);return calls.slice();};
  globalThis.boxaLab=lab;
  assert.deepEqual(await trial(),["prepare","launch","prompt",["write","t","ls\r"]]);
  prompt=false;
  assert.deepEqual(await trial(),["prepare","launch","prompt",["error","thread",true]]);
  prompt=true;
  lab.prepareCommand=async()=>{current={};return true;};
  assert.deepEqual(await trial(),[],"a changed view must not run the command");
  // Project scripts keep T3's own path.
  assert.deepEqual(await trial({id:"build",command:"make"}),["launch",["write","t","make\r"]]);
  allowed=false;
  assert.deepEqual(await trial(),[]);
}

function drawer() {
  let opened=0, wait;
  const make=load("nT",{K:()=>true,Cv:()=>[]});
  const press=make({e:{threadId:"thread"},t:{terminalOpen:false,terminalIds:[]},r:()=>true,i:[],a:[],l:new Set(),
    s:{launchTerminal(){opened++;}}});
  globalThis.boxaLab={embeddedTerminal:(ref,open)=>{assert.equal(ref.threadId,"thread");wait=open;return true;}};
  press();
  assert.equal(opened,0);
  wait();
  assert.equal(opened,1);
  globalThis.boxaLab.embeddedTerminal=()=>false;
  press();
  assert.equal(opened,2);
}

(async()=>{
  await gate();
  await commands();
  drawer();
  console.log("Compiled send gate, chat command and terminal drawer OK");
})().catch(error=>{console.error(error);process.exitCode=1;});
