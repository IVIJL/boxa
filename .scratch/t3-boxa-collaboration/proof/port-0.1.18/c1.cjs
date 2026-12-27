const {connect,cli,q,finish,id,wait}=require("/w/e2e/turn.cjs"); const fs=require("node:fs"); const F=process.env.HOME+"/fake/";
(async()=>{const s=JSON.parse(cli(["auth","session","issue","--scope","orchestration:read","--scope","orchestration:operate","--scope","settings:write","--scope","providers:manage","--label","e2e","--ttl","300s","--json"])); const c=await connect(s);
const send=(threadId,text)=>c.rpc("orchestration.dispatchCommand",{type:"message.dispatch",createdBy:"user",creationSource:"web",commandId:id(),threadId,messageId:id(),text,attachments:[],dispatchMode:{type:"start_immediately"}});
const runs=t=>q("select count(*) n from orchestration_v2_projection_runs where thread_id=?",t)[0].n;
const report=l=>{for(const x of fs.readFileSync(F+"api.log","utf8").trim().split("\n").map(JSON.parse).filter(x=>x.call||(x.result||"[]")!=="[]"))console.log(" ",l,x.api,x.box,x.model,"history",x.hist,"demo servers",JSON.stringify(x.demo),x.call?"calls a command":/boxa-proof-/.test(x.result)?"result ok":x.result.slice(0,200));fs.writeFileSync(F+"api.log","")};
fs.writeFileSync(F+"api.log","");
const old=q("select t.thread_id i,t.title from orchestration_v2_projection_threads t join orchestration_v2_projection_messages m on m.thread_id=t.thread_id where m.role='user' and json_extract(m.payload_json,'$.text')='RUNTOOL phase one' and t.thread_id not like 'import%'");
console.log("phase-one threads",old.map(t=>t.title));
console.log(JSON.stringify(await Promise.all(old.map(async t=>{const n=runs(t.i);await send(t.i,"RUNTOOL follow-up");return [t.title,await finish(c,t.i,n+1)]}))).slice(0,1500)); report("resume");
await c.rpc("server.updateSettings",{patch:{mcpServers:{relayed:{enabled:true,transport:{type:"stdio",command:process.execPath,args:["/w/e2e/mcp.cjs","relayed"],env:[]}},eagerone:{enabled:true,transport:{type:"stdio",command:process.execPath,args:["/w/e2e/mcp.cjs","eagerone"],env:[]}}},eagerMcpServers:["eagerone"]}});
const cfg=await c.rpc("server.getConfig",{}); const project=q("select project_id p from projection_projects where workspace_root like '%/sample'")[0].p;
const en=cfg.settings.projectSettingsOverrides[project].providerInstances;
const ins=cfg.providers.filter(p=>en[p.instanceId]?.enabled&&(/-host$/.test(p.instanceId)||/-p/.test(p.instanceId)));
console.log(JSON.stringify(await Promise.all(ins.map(async p=>{const m=p.models.map(m=>m.slug);const t=id();await c.rpc("orchestration.dispatchCommand",{type:"thread.create",createdBy:"user",creationSource:"web",commandId:id(),threadId:t,projectId:project,title:"MCP "+p.instanceId.slice(0,8),modelSelection:{instanceId:p.instanceId,model:m.find(x=>/astra|sonnet/.test(x))},runtimeMode:"approval-required",interactionMode:"default",branch:null,worktreePath:null});await send(t,"RUNTOOL mcp");return [p.instanceId.replace(/-p.*/,"-boxa"),await finish(c,t,1)]}))).slice(0,1500)); report("mcp");
console.log("command servers",fs.existsSync("/tmp/mcp-started.log")?[...new Set(fs.readFileSync("/tmp/mcp-started.log","utf8").trim().split("\n"))]:"none");
await c.rpc("server.updateSettings",{patch:{mcpServers:{relayed:null,eagerone:null},eagerMcpServers:[]}});
c.ws.close();cli(["auth","session","revoke",s.sessionId]);})().catch(e=>{console.error(e);process.exit(1)})
