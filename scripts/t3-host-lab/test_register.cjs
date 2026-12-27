"use strict";
// Run the real enrollment entry point against a private in-memory T3 fixture.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const entry = fs.readFileSync(path.join(__dirname, "register.cjs"), "utf8");

async function open(threads, {hostEnabled=true, fresh=false, legacy=false, model, repair=false, mode, globalMode}={}) {
  const ids = ["codex-p1", "claudeAgent-p1", "codex-host", "claudeAgent-host"];
  const providers = Object.fromEntries(ids.map(id => [id, {
    driver: id.split("-")[0], enabled: false, config: {binaryPath: "/test/" + id},
  }]));
  const initialModel = {instanceId: ids[0], model: "test"};
  const override = {
    textGenerationModelSelection: initialModel,
    providerInstances: Object.fromEntries(ids.map(id => [id, {enabled: true}])),
  };
  const input = {projectId: "one", root: "/test/one", providers, override};
  if (legacy) override.defaultModelSelection = initialModel;
  else input.initialModel = initialModel;
  let saved = fresh ? undefined : {providerInstances: structuredClone(override.providerInstances)};
  if (!hostEnabled) saved.providerInstances["codex-host"].enabled = false;
  if (model !== undefined) saved.defaultModelSelection = model;
  if (mode) saved.defaultRuntimeMode = mode;
  if (repair) delete saved.providerInstances[ids[0]];
  let writes = 0;
  const created = [];
  let result;
  const cli = args => {
    if (args[0] === "auth") return JSON.stringify({sessionId:"test"});
    assert.equal(args.slice(0,2).join(" "), "thread list");
    return JSON.stringify(threads);
  };
  const rpc = async (method, command) => {
    if (method === "server.getConfig") return {
      settings: {defaultRuntimeMode:globalMode, providerInstances: providers, projectSettingsOverrides: {one: saved}},
      providers: ids.map(instanceId => ({instanceId, enabled: true, status: "ready"})),
    };
    if (method === "server.updateSettings") {
      saved = JSON.parse(JSON.stringify(command.patch.projectSettingsOverrides.one));
      writes++;
      return;
    }
    assert.equal(method, "orchestration.dispatchCommand");
    assert.equal(command.type, "thread.create");
    created.push(command);
  };
  const modules = {
    "./probe.cjs": {cli, check(){}, connect: async () => ({rpc, ws: {close(){}}})},
    "./history.cjs": {recover: async () => {}},
    "node:fs": {readFileSync: f => f === 0 ? JSON.stringify(input) : "env"},
    "node:crypto": require("node:crypto"),
    "node:timers/promises": require("node:timers/promises"),
  };
  await vm.runInNewContext(entry, {
    require: name => modules[name], process: {env: {HOME: "/test"}}, AbortSignal,
    fetch: async () => ({json: async () => ({environmentId: "env"})}),
    console: {log: text => result = JSON.parse(text), error: (...args) => assert.fail(args.join(" "))},
  });
  const wrongMode = (mode ?? globalMode ?? "approval-required") !== "approval-required";
  if (wrongMode) assert.equal(saved.defaultRuntimeMode, "approval-required");
  assert.equal(writes, Number(fresh || repair || wrongMode || (model != null && !ids.includes(model.instanceId))),
               "An unset model must not trigger a settings rewrite");
  if (model === undefined || (model && !ids.includes(model.instanceId))) {
    assert.ok(!Object.hasOwn(saved, "defaultModelSelection"), "Leave the chat model automatic");
  } else {
    assert.deepEqual(saved.defaultModelSelection, model);
  }
  assert.equal(saved.providerInstances["codex-host"].enabled, hostEnabled);
  return {created, selected: result.thread};
}

async function test() {
  const fresh = await open([], {fresh:true});
  assert.equal(fresh.created.length, 1);
  assert.equal(fresh.created[0].title, "New thread", "T3 recognizes only the exact empty title");
  assert.equal(fresh.created[0].runtimeMode, "approval-required");
  assert.equal(fresh.selected, fresh.created[0].threadId);
  assert.deepEqual({...fresh.created[0].modelSelection}, {instanceId:"codex-p1",model:"test"});
  assert.equal((await open([], {hostEnabled:false})).created.length,1,"Do not re-enable a disabled HOST");
  for (const legacy of [false,true]) {
    const first = await open([], {legacy, fresh:true});
    assert.equal(first.created[0].modelSelection.instanceId, "codex-p1");
    await open([], {legacy});
    await open([], {legacy,mode:"full-access"});
    await open([], {legacy,globalMode:"auto"});
    await open([], {legacy,mode:"approval-required",globalMode:"auto"});
    await open([], {legacy, repair:true});
    await open([], {legacy, repair:true, model:null});
    await open([], {legacy, model:{instanceId:"codex-other",model:"stale"}});
    for (const repair of [true,false])
      await open([], {legacy, repair, model:{instanceId:"claudeAgent-p1",model:"my-choice"}});
  }
  for (const title of ["Nové vlákno", "New thread"]) {
    const empty = {threadId:"empty", projectId:"one", title, itemCount:0};
    const active = {...empty, threadId:"active", title:"Chosen name", itemCount:2};
    assert.deepEqual(await open([empty, active]), {created:[], selected:"active"});
    assert.deepEqual(await open([empty, {...active, settled:true}]), {created:[], selected:"empty"});
    assert.deepEqual(await open([{...empty, itemCount:1}, active]), {created:[], selected:"empty"});
  }
  console.log("Automatic and explicit models, legacy picker, titles and existing conversations OK");
}
test().catch(error => {console.error(error); process.exitCode = 1;});
