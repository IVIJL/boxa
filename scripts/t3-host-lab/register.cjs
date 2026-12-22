"use strict";
// Private helper called only by projects.py. The browser never supplies a
// provider path, a settings patch, an RPC method or a T3 session.
const {connect, cli} = require("./probe.cjs");
const {readFileSync} = require("node:fs");
const {randomUUID} = require("node:crypto");
const {setTimeout: wait} = require("node:timers/promises");
const {syncHistory,recover}=require("./history.cjs");
const {projectId,root,providers,override,initialModel,projectIds,history,manageOnly,recoveryOnly}=JSON.parse(readFileSync(0,"utf8"));
// T3 treats a translated placeholder as a deliberate title and skips generation.
const emptyTitle = "New thread";
const emptyTitles = new Set([emptyTitle, "Nové vlákno"]);
let step="identity";
async function main(){
  const url="http://127.0.0.1:39830/.well-known/t3/environment";
  const desc=await (await fetch(url,{redirect:"error",signal:AbortSignal.timeout(4000)})).json();
  const id=readFileSync(process.env.HOME+"/.local/state/boxa/t3-host-lab/data/userdata/environment-id","utf8");
  if(desc.environmentId!==id.trim())throw Error("unexpected environment");
  step="auth";
  const session=JSON.parse(cli(["auth","session","issue","--scope","orchestration:read",
    "--scope","orchestration:operate","--scope","settings:write","--scope","providers:manage",
    "--label","Boxa project enrollment","--ttl","300s","--json"]));
  let c;
  try {
    c=await connect(session);
    step="restore";
    await recover({rpc:c.rpc,cli});
    if(recoveryOnly) return;
    const get=()=>c.rpc("server.getConfig",{});
    const post=p=>c.rpc("server.updateSettings",p);
    step="config";
    const original=await get();
    let changed=false;
    for(const [instanceId,instance] of Object.entries(providers)){
      const old=original.settings.providerInstances[instanceId];
      if(old){
        if(old.driver!==instance.driver||old.config?.binaryPath!==instance.config.binaryPath||old.enabled!==false)
          throw Error("Provider conflict");
        continue;
      }
      step="create";
      await post({patch:{},providerInstanceMutation:{operation:"create",instanceId,instance}});
      changed=true;
    }
    const settings=(await get()).settings;
    const old=settings.projectSettingsOverrides[projectId]||{};
    const desired=Object.keys(providers);
    const box=desired.filter(id=>!id.endsWith("-host"));
    if(box.length!==2 || box.some(id=>!override.providerInstances[id]?.enabled))
      throw Error("Unexpected provider set");
    const choices={...override.providerInstances};
    for (const id of desired.filter(id=>id.endsWith("-host"))) {
      if (old.providerInstances?.[id]?.enabled===false) choices[id]={enabled:false};
    }
    const allowed=Object.keys(choices).filter(id=>choices[id].enabled);
    if(!allowed.every(id=>desired.includes(id))) throw Error("Unexpected provider set");
    // A picker still running the previous Python code sends the initial
    // thread model inside override. Never persist it as a project default.
    const {defaultModelSelection:legacyModel,...defaults}=override;
    const validDefault=old.defaultModelSelection==null || allowed.includes(old.defaultModelSelection.instanceId);
    const runtimeMode=old.defaultRuntimeMode ?? settings.defaultRuntimeMode ?? "approval-required";
    const configured=validDefault && runtimeMode==="approval-required" &&
        desired.every(id=>!!old.providerInstances?.[id]?.enabled===choices[id].enabled);
    if(!configured){
      step="project settings";
      const next={...defaults,...old,
        defaultRuntimeMode:"approval-required",
        providerInstances:{...old.providerInstances,...choices}};
      if(!validDefault) delete next.defaultModelSelection;
      await post({patch:{projectSettingsOverrides:{[projectId]:next}}});
      changed=true;
    }
    step="verify";
    let cfg=await get();
    if(manageOnly||(!changed&&box.some(id=>cfg.providers.find(p=>p.instanceId===id)?.status!=="ready"))){
      await Promise.all(box.map(instanceId=>c.rpc("server.refreshProviders",{instanceId,fresh:true,refreshModels:true})));
    }
    for(let i=0;i<42;i++){
      cfg=await get();
      if(box.every(id=>cfg.providers.some(p=>p.instanceId===id&&p.enabled&&p.status==="ready")))break;
      await wait(350);
    }
    const entry=cfg.settings.projectSettingsOverrides[projectId];
    if(!allowed.every(id=>entry?.providerInstances?.[id]?.enabled===true) ||
       Object.keys(entry.providerInstances).some(id=>entry.providerInstances[id].enabled&&!allowed.includes(id)))
      throw Error("Unexpected active provider");
    if(!box.every(id=>cfg.providers.some(p=>p.instanceId===id&&p.enabled)))throw Error("Provider unavailable");
    if(manageOnly){
      console.log(JSON.stringify({ready:box.every(id=>
        cfg.providers.some(p=>p.instanceId===id&&p.enabled&&p.status==="ready"))}));
      return;
    }
    step="history";
    let synced=null;
    if(history){
      try {
        synced=await syncHistory({rpc:c.rpc,cli,projectId,projectIds,root,pair:box});
      } catch {
        // A scanner failure must not make an otherwise working project unusable.
        // Recovery must succeed before the new threads can be opened.
        await recover({rpc:c.rpc,cli});
        synced={failed:true};
      }
    }
    step="list";
    const list=JSON.parse(cli(["thread","list","--json","--project",root]));
    const active=list.filter(t=>t.projectId===projectId&&!t.settled&&!t.snoozed);
    let thread=(active.find(t=>t.itemCount || !emptyTitles.has(t.title)) || active[0])?.threadId;
    if(!thread){
      step="thread create";
      // T3 requires a concrete model for this one empty thread.
      const modelSelection=initialModel ?? legacyModel;
      if(!box.includes(modelSelection?.instanceId) || providers[modelSelection.instanceId].driver!=="codex")
        throw Error("Unexpected initial provider");
      thread=randomUUID();
      await c.rpc("orchestration.dispatchCommand",{
        type:"thread.create",createdBy:"user",creationSource:"web",commandId:randomUUID(),
        threadId:thread,projectId,title:emptyTitle,modelSelection,
        runtimeMode:"approval-required",interactionMode:"default",branch:null,worktreePath:null
      });
    }
    console.log(JSON.stringify({thread,changed,synced,ready:box.filter(id=>
       cfg.providers.some(p=>p.instanceId===id&&p.status==="ready"))}));
  }finally{
    c?.ws.close();
    cli(["auth","session","revoke",session.sessionId]);
  }
}
main().catch(e=>{
  const tag=e.message.match(/"_tag":"([A-Za-z0-9]+Error)"/)?.[1];
  console.error("Enrollment failed at",step,tag||e.name);
  process.exitCode=1;
});
