"use strict";
// Run the real enrollment entry point against a private in-memory T3 fixture.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const entry = fs.readFileSync(path.join(__dirname, "register.cjs"), "utf8");

async function open(threads, hostEnabled=true) {
  const ids = ["codex-p1", "claudeAgent-p1", "codex-host", "claudeAgent-host"];
  const providers = Object.fromEntries(ids.map(id => [id, {
    driver: id.split("-")[0], enabled: false, config: {binaryPath: "/test/" + id},
  }]));
  const override = {
    defaultModelSelection: {instanceId: ids[0], model: "test"},
    providerInstances: Object.fromEntries(ids.map(id => [id, {enabled: true}])),
  };
  const input = {projectId: "one", root: "/test/one", providers, override};
  const saved = structuredClone(override);
  if (!hostEnabled) saved.providerInstances["codex-host"].enabled = false;
  const created = [];
  let result;
  const cli = args => {
    if (args[0] === "auth") return JSON.stringify({sessionId:"test"});
    assert.equal(args.slice(0,2).join(" "), "thread list");
    return JSON.stringify(threads);
  };
  const rpc = async (method, command) => {
    if (method === "server.getConfig") return {
      settings: {providerInstances: providers, projectSettingsOverrides: {one: saved}},
      providers: ids.map(instanceId => ({instanceId, enabled: true, status: "ready"})),
    };
    assert.equal(method, "orchestration.dispatchCommand");
    assert.equal(command.type, "thread.create");
    created.push(command);
  };
  const modules = {
    "./probe.cjs": {cli, connect: async () => ({rpc, ws: {close(){}}})},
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
  return {created, selected: result.thread};
}

async function test() {
  const fresh = await open([]);
  assert.equal(fresh.created.length, 1);
  assert.equal(fresh.created[0].title, "New thread", "T3 recognizes only the exact empty title");
  assert.equal(fresh.created[0].runtimeMode, "approval-required");
  assert.equal(fresh.selected, fresh.created[0].threadId);
  assert.equal((await open([],false)).created.length,1,"Do not re-enable a disabled HOST");
  for (const title of ["Nové vlákno", "New thread"]) {
    const empty = {threadId:"empty", projectId:"one", title, itemCount:0};
    const active = {...empty, threadId:"active", title:"Chosen name", itemCount:2};
    assert.deepEqual(await open([empty, active]), {created:[], selected:"active"});
    assert.deepEqual(await open([empty, {...active, settled:true}]), {created:[], selected:"empty"});
    assert.deepEqual(await open([{...empty, itemCount:1}, active]), {created:[], selected:"empty"});
  }
  console.log("New thread title, legacy placeholders and existing conversations OK");
}
test().catch(error => {console.error(error); process.exitCode = 1;});
