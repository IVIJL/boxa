"use strict";
// Verify the local settings without authenticating, launching agents or sending turns.
const {readFileSync}=require("node:fs");
const path=require("node:path");
const assert=require("node:assert/strict");
const lab=path.join(process.env.HOME,".local/state/boxa/t3-host-lab");
const cfg=JSON.parse(readFileSync(path.join(lab,"data/userdata/settings.json"),"utf8"));
let checked=0;
for (const project of Object.values(cfg.projectSettingsOverrides??{})) {
  const box=Object.entries(project.providerInstances??{}).filter(([id,p])=>
    p.enabled && /^(codex|claudeAgent)-p[a-f0-9]{20}$/.test(id));
  if (!box.length) continue;
  assert.equal(new Set(box.map(([id])=>id.split("-")[1])).size,1,"mixed Boxa providers");
  for (const [id] of box) {
    const item=cfg.providerInstances[id];
    assert.equal(item.enabled,false);
    assert.equal(item.driver,id.split("-")[0]);
    assert.equal(item.config.binaryPath,path.join(lab,"bin",id));
    checked++;
  }
}
assert.ok(checked,"No registered Boxa instances");
console.log("Verified project-scoped settings for",checked,"Boxa instances.");
