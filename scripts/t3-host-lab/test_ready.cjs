"use strict";
// Execute the actual readiness helper against a local provider catalog.
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");
const assert = require("node:assert/strict");
const source = fs.readFileSync(path.join(__dirname,"ready.cjs"),"utf8");
const pair=["codex-p1","claudeAgent-p1"];
async function trial(args) {
  const refreshed=[], instance=pair[1], calls=[];
  let answer;
  const providers=pair.map(id=>({instanceId:id,enabled:true,status:"ready",
    models:[{slug:"test",aliases:["other"]}]}));
  const settings={providerInstances:{},projectSettingsOverrides:{one:{providerInstances:{}}}};
  for (const id of pair) {
    settings.providerInstances[id]={enabled:false,driver:id.split("-")[0],
      config:{binaryPath:"/example/.local/state/boxa/t3-host-lab/bin/"+id}};
    settings.projectSettingsOverrides.one.providerInstances[id]={enabled:true};
  }
  const rpc=async(method,params)=>{
    calls.push(method);
    if(method==="server.getConfig") return {settings,providers};
    assert.equal(method,"server.refreshProviders");
    refreshed.push(params.instanceId);
  };
  const request=JSON.stringify({environment:"env",project:"one",model:"test",instance,pair,...args});
  const mocks={"./probe.cjs":{cli:()=>"{}",check(){},connect:async()=>({rpc,ws:{close(){}}})},
    "node:fs":{readFileSync:()=>request}};
  const context={process:{env:{HOME:"/example"}},require:x=>mocks[x]??require(x),
    fetch:async()=>({json:async()=>({environmentId:"env"})}),AbortSignal,
    console:{log:s=>answer=JSON.parse(s)}};
  await vm.runInNewContext(source,context);
  assert.ok(!context.process.exitCode);
  return {refreshed,answer,calls};
}
(async()=>{
  assert.deepEqual((await trial({started:true})).refreshed,[pair[1]]);
  assert.deepEqual((await trial({started:false})).refreshed,[]);
  const cached=await trial({catalog:{one:pair}});
  assert.deepEqual(cached.calls,["server.getConfig"]);
  assert.deepEqual(cached.answer[pair[1]],["test","other"]);
  console.log("Read-only catalog and selected provider refresh OK");
})().catch(err=>{console.error(err);process.exitCode=1;});
