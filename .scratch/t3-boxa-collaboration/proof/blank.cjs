// Only for the offline, empty sandbox in smoke.py. Use Lab's existing
// RPC transport and local T3 CLI. No model calls, history imports or sends.
const {execFileSync}=require("node:child_process");
const {randomUUID}=require("node:crypto");
const {connect}=require("/integration/probe.cjs");
const assert=require("node:assert/strict");
const [bin,projectId,environmentId]=process.argv.slice(2);
assert(["/old/t3","/test/new/t3"].includes(bin));
assert.equal(process.env.HOME,"/tmp/user");
const base="/tmp/labtest";
const cli=(...a)=>execFileSync(bin,[...a,"--base-dir",base],{encoding:"utf8",stdio:["ignore","pipe","ignore"],timeout:18000});
(async()=>{
  const describe=await fetch("http://127.0.0.1:39830/.well-known/t3/environment");
  assert.equal((await describe.json()).environmentId,environmentId);
  const local=JSON.parse(cli("auth","session","issue","--scope","orchestration:read",
    "--scope","orchestration:operate","--label","Disposable upgrade smoke","--ttl","90s","--json"));
  let conn;
  try {
    conn=await connect(local);
    const cfg=await conn.rpc("server.getConfig",{});
    assert(cfg.providers);
    if(bin==="/old/t3"){
      for(const driver of ["codex","claudeAgent"]){
        const threadId=randomUUID();
        await conn.rpc("orchestration.dispatchCommand",{
          type:"thread.create",createdBy:"user",creationSource:"web",commandId:randomUUID(),
          threadId,projectId,title:"Empty "+driver,
          modelSelection:{instanceId:driver,model:driver==="codex"?"gpt-5.4":"claude-sonnet-4-6"},
          runtimeMode:"approval-required",interactionMode:"default",branch:null,worktreePath:null
        });
        if(driver==="codex")await conn.rpc("orchestration.dispatchCommand",{
          type:"thread.settle",threadId,commandId:randomUUID(),settledAt:new Date().toISOString()
        });
      }
    }
    console.log("Lab transport OK on "+bin);
  } finally {
    conn?.ws.close();
    cli("auth","session","revoke",local.sessionId);
  }
})().catch(err=>{console.error(err.message.slice(0,200));process.exitCode=1;});

