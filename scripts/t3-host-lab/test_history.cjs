"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const os=require("node:os");
const home=fs.mkdtempSync(path.join(os.tmpdir(),"boxa-history-"));
const lab=path.join(home,".local/state/boxa/t3-host-lab");
fs.mkdirSync(lab,{recursive:true});
const original=process.env.HOME;
process.env.HOME=home;
const {syncHistory,plan,recover}=require("./history.cjs");
process.env.HOME=original;
const pair=["codex","claudeAgent"].map(d=>d+"-p"+"a".repeat(20));
const config={providerInstances:{},projectSettingsOverrides:{
  one:{providerInstances:Object.fromEntries(pair.map(id=>[id,{enabled:true}]))},
  two:{providerInstances:{codex:{enabled:true}},defaultRuntimeMode:"approval-required"}
}};
for(const name of ["codex","claudeAgent",...pair,"codex-host","claudeAgent-host"])
  config.providerInstances[name]={driver:name.split("-")[0],enabled:false,config:{binaryPath:lab+"/bin/"+name}};
const rows=[];
const commands=[];
let failure=false;
function thread(id,provider=pair[0]){
  return {projectId:"one",providerInstanceId:provider,threadId:"import:"+provider+":"+id,
    settled:true,runtimeMode:"full-access",updatedAt:"2026-10-10T00:00:00Z"};
}
const request={projectId:"one",root:"/test/one",projectIds:["one","two"],pair,
  cli:()=>JSON.stringify(rows),
  rpc:async (tag,input)=>{
    switch(tag) {
      case "server.getConfig": return {settings:structuredClone(config)};
      case "server.updateSettings":{
        if (input.patch.projectSettingsOverrides)
          Object.assign(config.projectSettingsOverrides,input.patch.projectSettingsOverrides);
        const m=input.providerInstanceMutation;
        if(m){
          assert.ok(pair.includes(m.instanceId));
          assert.equal(config.projectSettingsOverrides.two.providerInstances[m.instanceId].enabled,false);
          config.providerInstances[m.instanceId]=m.instance;
        }
        break;
      }
      case "agentSessions.scan":
        assert.ok(pair.every(id=>config.providerInstances[id].enabled));
        if(failure) throw Error("scan failed");
        return {};
      case "agentSessions.import":
        assert.deepEqual(input,{projectId:"one",expectedWorkspaceRoot:"/test/one"});
        if(rows.length!==1)return {importedCount:0,skippedCount:0};
        rows.push(thread("new"),thread("other",pair[1]),{...thread("fallback"),settled:false});
        return {importedCount:3,skippedCount:0};
      case "orchestration.dispatchCommand":{
        const t=rows.find(t=>t.threadId===input.threadId);
        commands.push(input.type);
        if(input.type==="thread.runtime-mode.set")t.runtimeMode=input.runtimeMode;
        else {
          assert.equal(input.type,"thread.settle");
          assert.equal(t.settled,false);
          assert.equal(input.settledAt,t.updatedAt);
          assert.equal(t.runtimeMode,"approval-required");
          t.settled=true;
        }
        break;
      }
      default: throw Error("Unexpected RPC");
    }
  }
};
async function test(){
  rows.push(thread("manually-closed"));
  const conflict=structuredClone(config);
  conflict.providerInstances["codex-host"].enabled=true;
  assert.throws(()=>plan(conflict,"one",request.projectIds,pair));
  await syncHistory(request);
  assert.ok(rows.every(t=>t.settled));
  assert.ok(rows.slice(1).every(t=>t.runtimeMode==="approval-required"));
  assert.equal(rows[0].runtimeMode,"full-access");
  assert.deepEqual(commands,["thread.runtime-mode.set","thread.runtime-mode.set","thread.runtime-mode.set","thread.settle"]);
  assert.equal(config.projectSettingsOverrides.two.defaultRuntimeMode,"approval-required");
  assert.ok(Object.values(config.providerInstances).every(p=>p.enabled===false));
  rows[1].settled=false;
  await syncHistory(request);
  assert.equal(commands.length,4);
  assert.deepEqual(rows.map(t=>t.settled),[true,false,true,true]);
  failure=true;
  await assert.rejects(syncHistory(request),/scan failed/);
  assert.ok(Object.values(config.providerInstances).every(p=>p.enabled===false));
  assert.equal(await recover(request),0);
  assert.equal(fs.existsSync(path.join(lab,"pending-import.json")),false);
  for (const raw of ["{",JSON.stringify({projectId:"gone",pair,before:[],paths:{}})]) {
    fs.writeFileSync(path.join(lab,"pending-import.json"),raw);
    for(const id of pair)config.providerInstances[id].enabled=true;
    await recover(request);
    assert.ok(pair.every(id=>config.providerInstances[id].enabled===false));
    const saved=fs.readdirSync(lab).filter(name=>name.startsWith("quarantined-import-"));
    assert.equal(saved.length,1);
    fs.unlinkSync(path.join(lab,saved[0]));
    assert.equal(await recover(request),0);
  }
  console.log("Scoped scan, rollback, supervision, settled imports and manual reopen OK");
}
test().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>{
  fs.rmdirSync(lab);
  fs.rmdirSync(path.dirname(lab));
  fs.rmdirSync(path.join(home,".local/state"));
  fs.rmdirSync(path.join(home,".local"));
  fs.rmdirSync(home);
});
