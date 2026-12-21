"use strict";
// This process cannot dispatch turns or write T3 settings.
const {cli,connect} = require("./probe.cjs");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const {setTimeout: wait} = require("node:timers/promises");

async function ready() {
  const {environment,project,instance,pair,started,model,catalog} = JSON.parse(readFileSync(0,"utf8"));
  const info = await fetch("http://127.0.0.1:39830/.well-known/t3/environment",
    {signal:AbortSignal.timeout(3000),redirect:"error"});
  if ((await info.json()).environmentId !== environment || (!catalog && !pair.includes(instance))) throw Error();
  const session = JSON.parse(cli(["auth","session","issue","--scope","orchestration:read",
    "--label","Boxa wake","--ttl","90s","--json"]));
  let c;
  try {
    c = await connect(session);
    function models(config,projectId,id) {
      const provider = config.settings.providerInstances[id];
      const allowed = config.settings.projectSettingsOverrides[projectId]?.providerInstances?.[id];
      const wrapper = path.join(process.env.HOME,".local/state/boxa/t3-host-lab/bin",id);
      if (allowed?.enabled !== true || provider?.enabled !== false ||
          provider.driver !== id.split("-")[0] || provider.config?.binaryPath !== wrapper) return null;
      const live = config.providers.find(p=>p.instanceId===id && p.enabled && p.status==="ready");
      return live?.models.flatMap(m=>[m.slug,...(m.aliases??[])]) ?? [];
    }
    // One read for all eligible running Projects, never refresh a provider
    // or launch a CLI in a Container from this background path.
    if (catalog) {
      const config = await c.rpc("server.getConfig",{});
      const result = {};
      for (const [pid,ids] of Object.entries(catalog)) {
        for (const id of ids) result[id] = models(config,pid,id) ?? [];
      }
      console.log(JSON.stringify(result));
      return;
    }
    async function check() {
      const available = models(await c.rpc("server.getConfig",{}),project,instance);
      if (available === null) throw Error();
      return available.includes(model);
    }
    const ok = await check();
    if (ok && !started) return;
    await c.rpc("server.refreshProviders",{instanceId:instance,fresh:true,refreshModels:true});
    for (let i=0;i<36;i++) {
      if (await check()) return;
      await wait(350);
    }
    throw Error();
  } finally {
    c?.ws.close();
    cli(["auth","session","revoke",session.sessionId]);
  }
}
ready().catch(()=>{process.exitCode=1;});
