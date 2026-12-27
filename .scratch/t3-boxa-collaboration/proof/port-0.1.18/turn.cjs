// turn.cjs <phase> : real turns through the installed Lab transport.
const {randomUUID:id}=require("node:crypto"); const {DatabaseSync}=require("node:sqlite");
const lab=process.env.HOME+"/.local/state/boxa/t3-host-lab";
const {connect,cli}=require(process.env.HOME+"/.local/share/boxa/scripts/t3-host-lab/probe.cjs");
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const q=(s,...a)=>{const d=new DatabaseSync(lab+"/data/userdata/statev2.sqlite",{readOnly:true,timeout:3000});try{return d.prepare(s).all(...a)}finally{d.close()}};
async function finish(c,threadId,runs){
  const seen=new Set(); const t0=Date.now();
  while(Date.now()-t0<45000){
    for(const r of q("select runtime_request_id i,kind,status from orchestration_v2_projection_runtime_requests where thread_id=? and status='pending'",threadId)){
      if(seen.has(r.i))continue; seen.add(r.i);
      await c.rpc("orchestration.dispatchCommand",{type:"runtime-request.respond",commandId:id(),threadId,requestId:r.i,decision:"accept"});
    }
    const rows=q("select status,completed_at from orchestration_v2_projection_runs where thread_id=? order by ordinal",threadId);
    if(rows.length>=runs&&rows.every(r=>r.completed_at))return {status:rows.map(r=>r.status),approvals:seen.size,
      last:q("select payload_json p from orchestration_v2_projection_messages where thread_id=? and role='assistant' order by created_at desc limit 1",threadId).map(r=>JSON.parse(r.p).text)[0]};
    await wait(200);
  }
  return {timeout:true,rows:q("select status,payload_json from orchestration_v2_projection_runs where thread_id=?",threadId)};
}
async function upload(c,name,body){
  const u=await c.rpc("attachments.createUploadUrl",{type:"file",name,mimeType:"text/plain",sizeBytes:body.length});
  const r=await fetch("http://127.0.0.1:39830"+u.relativeUrl,{method:process.env.UP||"POST",headers:{"Content-Type":"text/plain"},body});
  if(!r.ok)throw Error("upload "+r.status+await r.text());
  return {type:"file",id:u.attachmentId,name,mimeType:"text/plain",sizeBytes:body.length};
}
module.exports={connect,cli,q,finish,upload,id,wait,lab};
if(require.main===module)(async()=>{
  const s=JSON.parse(cli(["auth","session","issue","--scope","orchestration:read","--scope","orchestration:operate","--scope","settings:write","--scope","providers:manage","--label","e2e","--ttl","300s","--json"]));
  const c=await connect(s);
  try{
    const cfg=await c.rpc("server.getConfig",{});
    for(const p of cfg.providers.filter(p=>p.enabled||/-(p|host)/.test(p.instanceId)))console.log(p.instanceId,p.status,p.message||"",p.models.slice(0,3).map(m=>m.slug).join());
    const project=Object.fromEntries(q("select workspace_root r,project_id p from projection_projects where deleted_at is null").map(x=>[x.r.split("/").pop(),x.p]));
    const box=cfg.providers.map(p=>p.instanceId).filter(i=>/-p/.test(i)&&cfg.settings.projectSettingsOverrides[project.sample].providerInstances[i]?.enabled);
    const results=await Promise.all([...box,"codex-host","claudeAgent-host"].map(async(instanceId,n)=>{
      const models=cfg.providers.find(p=>p.instanceId===instanceId).models.map(m=>m.slug);
      const model=instanceId.startsWith("codex")?(models.includes("gpt-6.3-astra")?"gpt-6.3-astra":models[0]):models.find(m=>/sonnet/.test(m))||models[0];
      const threadId=id();
      await c.rpc("orchestration.dispatchCommand",{type:"thread.create",createdBy:"user",creationSource:"web",commandId:id(),threadId,projectId:project.sample,title:"E2E "+instanceId.split("-")[0]+(/host/.test(instanceId)?" HOST":" Boxa"),modelSelection:{instanceId,model},runtimeMode:"approval-required",interactionMode:"default",branch:null,worktreePath:null});
      const attachments=n<2?[await upload(c,"note-"+n+".txt",Buffer.from("synthetic attachment "+n))]:[];
      await c.rpc("orchestration.dispatchCommand",{type:"message.dispatch",createdBy:"user",creationSource:"web",commandId:id(),threadId,messageId:id(),text:"RUNTOOL phase "+process.argv[2],attachments,dispatchMode:{type:"start_immediately"}});
      const r=await finish(c,threadId,1);
      if(n===0)await c.rpc("orchestration.dispatchCommand",{type:"thread.settle",threadId,commandId:id(),settledAt:new Date().toISOString()});
      return [instanceId,model,JSON.stringify(r).slice(0,900)];
    }));
    for(const r of results)console.log(...r);
  }finally{c.ws.close();cli(["auth","session","revoke",s.sessionId]);}
})().catch(e=>{console.error(e);process.exit(1)});
