"use strict";
// T3 v0.1.16 scans globally enabled provider homes, deduplicating by home.
// Each Lab project shares these homes. Its own pair must be the only scan
// sources, and the other projects must keep their effective settings.
const drivers = ["codex","claudeAgent"];
const fs = require("node:fs");
const {randomUUID} = require("node:crypto");
const lab = process.env.HOME+"/.local/state/boxa/t3-host-lab";
const pending = lab + "/pending-import.json";

function checkpoint(record) {
  fs.writeFileSync(pending+".tmp",JSON.stringify(record),{mode:0o600});
  fs.renameSync(pending+".tmp",pending);
}

function listImported(cli,projectId,pair) {
  const rows=JSON.parse(cli(["thread","list","--json","--project",projectId]));
  return rows.filter(t => t.projectId===projectId && pair.includes(t.providerInstanceId)
      && t.threadId.startsWith("import:"+t.providerInstanceId+":"));
}

// T3 imports settled threads in full access. Keep the original settled date
// and supervise only fresh imports. A later sync must respect manual changes.
async function finishImports({rpc,cli,record,save}) {
  const {projectId,pair,before}=record;
  const fresh=listImported(cli,projectId,pair).filter(t=>!before.includes(t.threadId));
  const dispatch = (threadId,props)=>rpc("orchestration.dispatchCommand",{
    commandId:randomUUID(),threadId,...props
  });
  for (const t of fresh) {
    if (t.latestRunId || t.snoozed || t.pinned) continue;
    if (t.runtimeMode!=="approval-required")
      await dispatch(t.threadId,{type:"thread.runtime-mode.set",runtimeMode:"approval-required"});
    if (!t.settled)
      await dispatch(t.threadId,{type:"thread.settle",settledAt:t.updatedAt});
    before.push(t.threadId);
    save(record);
  }
  return fresh.length;
}

function api(rpc) {
  return {
    read:async () => (await rpc("server.getConfig",{})).settings,
    set:(instanceId,instance,enabled) => rpc("server.updateSettings", {
      patch:{},providerInstanceMutation:{operation:"upsert",instanceId,instance:{...instance,enabled}}
    })
  };
}

async function recover({rpc,cli}) {
  if (!fs.existsSync(pending)) return 0;
  let record;
  try {
    record=JSON.parse(fs.readFileSync(pending,"utf8"));
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
  }
  // Never treat a journal as an authority for what we may toggle. Disable
  // only Lab-managed global instances with their original host wrapper.
  const {read,set}=api(rpc);
  const settings=await read();
  const managed = Object.entries(settings.providerInstances).filter(([id,p])=>
    /^(codex|claudeAgent)-p[a-f0-9]{20}$/.test(id) &&
    id.startsWith(p.driver+"-") && p.config?.binaryPath===lab+"/bin/"+id);
  for (const [id,p] of managed) {
    if (p.enabled===true) await set(id,p,false);
  }
  const after=await read();
  if (managed.some(([id])=>after.providerInstances[id]?.enabled!==false)) throw Error("Restore failed");
  const valid = record && typeof record.projectId==="string" &&
    Array.isArray(record.before) && record.before.every(id=>typeof id==="string") &&
    Array.isArray(record.pair) && record.pair.length===2 &&
    drivers.every(driver=>record.pair.some(id=>typeof id==="string" && id.startsWith(driver+"-"))) &&
    record.pair.every(id=>managed.some(([key])=>key===id) &&
      after.providerInstances[id]?.config?.binaryPath===record.paths?.[id] &&
      after.projectSettingsOverrides[record.projectId]?.providerInstances?.[id]?.enabled===true) &&
    record.pair[0].split("-")[1]===record.pair[1].split("-")[1];
  if (!valid) {
    fs.renameSync(pending,lab+"/quarantined-import-"+randomUUID()+".json");
    console.warn("Boxa set aside an invalid or obsolete import journal.");
    return 0;
  }
  const count=await finishImports({rpc,cli,record,save:checkpoint});
  fs.unlinkSync(pending);
  return count;
}
function plan(settings, projectId, projectIds, pair) {
  const sources = settings.providerInstances;
  if (pair.length !== 2 || !projectIds.includes(projectId) ||
      !drivers.every(driver => pair.some(id => sources[id]?.driver === driver)) ||
      pair.some(id => id.endsWith("-host") || sources[id].enabled !== false ||
        sources[id].environment?.length || sources[id].config?.homePath ||
        sources[id].config?.shadowHomePath || sources[id].config?.enabled === false))
    throw Error("Unexpected source");
  if (!drivers.every(id=>sources[id]) || Object.values(sources).some(p=>
      drivers.includes(p.driver) && p.enabled !== false || p.driver === "pi" && p.enabled === true))
    throw Error("Ambiguous scanner");
  const extra = {};
  for (const id of projectIds) {
    const item = settings.projectSettingsOverrides[id];
    if (!item || !item.providerInstances) throw Error("Unmanaged project");
    const providers = {...item.providerInstances};
    for (const name of pair) {
      if ((providers[name]?.enabled === true) !== (id === projectId)) throw Error("Conflicting route");
      if (id !== projectId && providers[name]?.enabled !== false) {
        providers[name] = {...providers[name],enabled:false};
        extra[id] = {...item,providerInstances:providers};
      }
    }
  }
  return extra;
}

async function syncHistory({rpc,cli,projectId,projectIds,root,pair}) {
  const {read,set}=api(rpc);
  const settings = await read();
  const extra = plan(settings,projectId,projectIds,pair);
  if (Object.keys(extra).length) {
    await rpc("server.updateSettings",{patch:{projectSettingsOverrides:extra}});
    if (Object.keys(plan(await read(),projectId,projectIds,pair)).length) throw Error("Routes not locked");
  }
  if (fs.existsSync(pending)) throw Error("Unfinished import");
  checkpoint({projectId,pair,
    paths:Object.fromEntries(pair.map(id=>[id,settings.providerInstances[id].config.binaryPath])),
    before:listImported(cli,projectId,pair).map(t=>t.threadId)});
  let result;
  try {
    for (const id of pair) {
      await set(id,settings.providerInstances[id],true);
    }
    const current = await read();
    for (const [id,p] of Object.entries(current.providerInstances)) {
      if ([...drivers,"pi"].includes(p.driver) && (p.enabled === true) !== pair.includes(id))
        throw Error("Source changed");
    }
    // Refresh T3's per-server candidate cache on every request. Never pass
    // session contents, credentials or provider names to the picker.
    await rpc("agentSessions.scan",{});
    result=await rpc("agentSessions.import",{projectId,expectedWorkspaceRoot:root});
  } finally {
    await recover({rpc,cli});
  }
  return result;
}
module.exports={syncHistory,plan,recover};
