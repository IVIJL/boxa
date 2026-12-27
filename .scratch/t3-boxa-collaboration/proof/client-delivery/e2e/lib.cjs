// Drives Chromium over its debugging port and reads the four boundaries behind the page: T3's database,
// requests at the picker's socket, starts at the launcher, and what the real CLIs received.
const fs = require("node:fs");
const { DatabaseSync } = require("node:sqlite");
const { execFileSync } = require("node:child_process");

const HOME = process.env.HOME;
const LAB = HOME + "/.local/state/boxa/t3-host-lab";
const FAKE = "/home/tester/fake/";
const OUT = "/home/tester/out/";
const T3 = "http://127.0.0.1:39830";
const PICKER = "http://127.0.0.1:39831";
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const say = (...words) => console.log(...words);

let failures = 0;
/** One line per expectation. The step fails at the end if any did. */
function check(name, ok, detail = "") {
  if (!ok) failures += 1;
  say(ok ? "  ok  " : "  FAIL", name, detail === "" ? "" : "| " + (typeof detail === "string" ? detail : JSON.stringify(detail)));
  return ok;
}

async function browser(method, path) {
  return (await fetch("http://127.0.0.1:9222" + path, { method })).json();
}

/** Attaches to the first tab, to the one with this id, to a new one, or to the browser itself. */
async function page({ fresh = false, id: wanted, socketUrl } = {}) {
  const target = socketUrl ? { webSocketDebuggerUrl: socketUrl } : fresh
    ? await browser("PUT", "/json/new?about:blank")
    : (await browser("GET", "/json")).find((entry) => entry.type === "page" && (!wanted || entry.id === wanted));
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  let last = 0;
  const calls = new Map();
  const logs = [];
  const requests = [];
  const send = (method, params = {}) =>
    new Promise((done, fail) => {
      calls.set(++last, [done, fail]);
      socket.send(JSON.stringify({ id: last, method, params }));
    });
  socket.onmessage = ({ data }) => {
    const { id, method, params, result, error } = JSON.parse(data);
    if (id) {
      const [done, fail] = calls.get(id);
      calls.delete(id);
      return error ? fail(Error(error.message)) : done(result);
    }
    if (method === "Runtime.exceptionThrown") {
      logs.push("exception " + (params.exceptionDetails.exception?.description ?? params.exceptionDetails.text).slice(0, 300));
    } else if (method === "Runtime.consoleAPICalled" && params.type === "error") {
      logs.push("console " + params.args.map((arg) => arg.value ?? arg.description).join(" ").slice(0, 300));
    } else if (method === "Log.entryAdded" && params.entry.level === "error") {
      logs.push("log " + params.entry.text.slice(0, 200) + " " + (params.entry.url ?? ""));
    } else if (method === "Page.javascriptDialogOpening") {
      logs.push("dialog " + params.message);
      void send("Page.handleJavaScriptDialog", { accept: self.acceptDialogs });
    } else if (method === "Network.responseReceived") {
      requests.push({ url: params.response.url, type: params.response.mimeType, cached: params.response.fromDiskCache });
    }
  };
  for (const domain of socketUrl ? [] : ["Runtime", "Page", "Log", "Network"]) await send(domain + ".enable");
  const js = async (expression) => {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  const until = async (expression, ms = 15000) => {
    const end = Date.now() + ms;
    for (;;) {
      const value = await js(expression).catch(() => undefined);
      if (value) return value;
      if (Date.now() > end) throw Error("not in " + ms + " ms: " + expression.slice(0, 160));
      await wait(100);
    }
  };
  const key = async (name, code, vk, modifiers = 0, text) => {
    for (const type of ["keyDown", "keyUp"]) {
      await send("Input.dispatchKeyEvent", { type, key: name, code, windowsVirtualKeyCode: vk, modifiers, ...(type === "keyDown" && text ? { text } : {}) });
    }
  };
  const click = async (element, ms) => {
    const [x, y] = await until(`(() => {
      const found = ${element};
      if (!found) return;
      found.scrollIntoView({ block: "nearest" });
      const box = found.getBoundingClientRect();
      return box.width ? [box.x + box.width / 2, box.y + box.height / 2] : 0;
    })()`, ms);
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
    for (const type of ["mousePressed", "mouseReleased"]) {
      await send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
    }
  };
  const self = {
    acceptDialogs: true, send, js, until, key, click, logs, requests, target,
    go: (url) => send("Page.navigate", { url }),
    reload: () => send("Page.reload"),
    text: () => js("document.body.innerText"),
    type: (text) => send("Input.insertText", { text }),
    enter: () => key("Enter", "Enter", 13, 0, "\r"),
    escape: () => key("Escape", "Escape", 27),
    shot: async (name, clip) => {
      const { data } = await send("Page.captureScreenshot", { format: "png", ...(clip ? { clip: { scale: 1, ...clip } } : {}) });
      fs.writeFileSync(OUT + name + ".png", Buffer.from(data, "base64"));
    },
    detach: async () => socket.close(),
    close: async () => {
      socket.close();
      if (fresh) await fetch("http://127.0.0.1:9222/json/close/" + target.id);
    },
  };
  return self;
}

const query = (sql, ...values) => {
  const db = new DatabaseSync(LAB + "/data/userdata/statev2.sqlite", { readOnly: true, timeout: 3000 });
  try { return db.prepare(sql).all(...values); } finally { db.close(); }
};
const lines = (file) => (fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map((line) => JSON.parse(line)) : []);

/** Every turn with this text that reached a real CLI, with the permission it was really given. */
function received(text) {
  const found = [];
  for (const name of fs.readdirSync(FAKE + "stdin").filter((file) => file.endsWith(".in")).sort()) {
    const [cli, where] = name.split(".");
    const started = fs.readFileSync(FAKE + "stdin/" + name.replace(/in$/, "args"), "utf8");
    if (started.includes("--no-session-persistence")) continue; // titles and probes, not turns
    let mode = /--permission-mode=(\S+)/.exec(started)?.[1] ?? "default";
    for (const line of fs.readFileSync(FAKE + "stdin/" + name, "utf8").split("\n")) {
      let entry;
      try { entry = JSON.parse(line); } catch { continue; }
      if (entry.request?.subtype === "set_permission_mode") mode = entry.request.mode;
      // Claude gets a message that declines a waiting approval as the reason of the refusal.
      const reason = entry.type === "control_response" && entry.response?.response?.behavior === "deny" && entry.response.response.message;
      const content = cli === "claude" ? reason || (entry.type === "user" && entry.message?.content) : entry.method === "turn/start" && entry.params.input;
      if (!content || !JSON.stringify(content).includes(text)) continue;
      const images = Array.isArray(content) ? content.filter((part) => /image/i.test(part.type)).length : 0;
      if (cli === "codex") mode = `${JSON.stringify(entry.params.approvalPolicy).replaceAll('"', "")}/${entry.params.sandboxPolicy.type}/${entry.params.approvalsReviewer}`;
      found.push({ cli, where, mode, images, ...(reason ? { as: "refusal" } : {}) });
    }
  }
  return found;
}
/** Starts or stops the stand-in of a Boxa. Stopping ends everything that runs in it, like a real one. */
const sleep = (name, asleep = true) => {
  const boxes = JSON.parse(fs.readFileSync(FAKE + "boxes.json"));
  boxes["boxa-" + name].running = !asleep;
  fs.writeFileSync(FAKE + "boxes.json", JSON.stringify(boxes));
  for (const pid of asleep ? fs.readdirSync("/proc").filter((entry) => /^\d+$/.test(entry)) : []) {
    try {
      if (fs.readFileSync(`/proc/${pid}/environ`, "utf8").split("\0").includes("BOX=boxa-" + name)) process.kill(Number(pid), "SIGKILL");
    } catch { /* gone already */ }
  }
};
const isRunning = (name) => JSON.parse(fs.readFileSync(FAKE + "boxes.json"))["boxa-" + name].running;
const flag = (name, on) => (on ? fs.writeFileSync(FAKE + name, "") : fs.rmSync(FAKE + name, { force: true }));
/** Everything a send leaves behind the page. Two of them subtracted say what one action did. */
function boundary(id, text) {
  const asked = lines(FAKE + "picker.jsonl").filter((line) => line.path === "/wake" && line.body);
  return {
    wakeRequests: asked.length,
    lastWake: asked.at(-1)?.body,
    starts: lines(FAKE + "launcher.log").filter((line) => line[1] === "start").length,
    turns: runs(id).length,
    messages: messages(id).filter((message) => message.text.includes(text)).length,
    received: received(text).length,
  };
}
const since = (before, after) => Object.fromEntries(Object.keys(before).filter((key) => key !== "lastWake").map((key) => [key, after[key] - before[key]]));

const EDITOR = 'document.querySelector("[contenteditable=true]")';
const button = (label) => `[...document.querySelectorAll("button")].find((e) => e.getBoundingClientRect().width && new RegExp(${JSON.stringify(label)}).test((e.getAttribute("aria-label") || "") + "|" + e.innerText.trim()))`;

// --- T3's own protocol, for seeding threads and approving commands without the page ---
const { randomUUID } = require("node:crypto");
async function withRpc(run) {
  const { connect, cli } = require(HOME + "/.local/share/boxa/scripts/t3-host-lab/probe.cjs");
  const scopes = ["orchestration:read", "orchestration:operate", "settings:write", "providers:manage"].flatMap((name) => ["--scope", name]);
  const session = JSON.parse(cli(["auth", "session", "issue", ...scopes, "--label", "e2e", "--ttl", "300s", "--json"]));
  const connection = await connect(session);
  try {
    return await run(connection.rpc, (command) => connection.rpc("orchestration.dispatchCommand", { commandId: randomUUID(), ...command }));
  } finally {
    connection.ws.close();
    cli(["auth", "session", "revoke", session.sessionId]);
  }
}

const RUNS = "select run_id id,status,completed_at done,payload_json payload from orchestration_v2_projection_runs where thread_id=? order by ordinal";
const runs = (thread) => query(RUNS, thread);
const thread = (title) => query("select t.thread_id id,p.project_id project,p.workspace_root root,t.runtime_mode mode,t.payload_json payload from orchestration_v2_projection_threads t join projection_projects p using(project_id) where t.title=? and t.deleted_at is null", title)[0];
const messages = (id, role = "user") => query("select payload_json payload from orchestration_v2_projection_messages where thread_id=? and role=? order by created_at", id, role).map((row) => JSON.parse(row.payload));
async function poll(what, read, ms = 40000) {
  const end = Date.now() + ms;
  for (;;) {
    const value = read();
    if (value) return value;
    if (Date.now() > end) throw Error("not in " + ms + " ms: " + what);
    await wait(100);
  }
}
/** Waits until a thread has `count` runs and all of them ended. */
const settledRuns = (id, count, ms) => poll(count + " finished runs", () => { const all = runs(id); return all.length >= count && all.every((run) => run.done) && all; }, ms);

// --- What a user does in the page ---
const LAUNCHER = HOME + "/.local/share/boxa/scripts/t3-host-lab/launch.py";
/** Through the picker's private link, as the Lab's shortcut does. */
async function signIn(tab) {
  await tab.go(execFileSync("python3", ["-IB", LAUNCHER, "--pair"], { encoding: "utf8" }).trim());
  await tab.until('location.port === "39830" && location.pathname !== "/pair" && document.body.innerText.length > 60', 30000);
}
const environment = () => fs.readFileSync(LAB + "/data/userdata/environment-id", "utf8").trim();
async function open(tab, title, { ready = 1200 } = {}) {
  const found = thread(title);
  await tab.go(T3 + "/" + environment() + "/" + found.id);
  await tab.until(`location.pathname.endsWith("${found.id}") && !!${EDITOR}`, 30000);
  await wait(ready);
  return found.id;
}
/** Which client the page runs, from its own state and not from its address. */
async function client(tab) {
  const found = 'typeof boxaLab === "object" ? "compiled" : document.querySelector("meta[name=boxa-lab]") ? "candidate" : null';
  // T3 loads its page again after signing in, and a document that is still empty has neither mark.
  return tab.until(found, 5000).catch(async () => "neither, " + (await tab.js("location.href + ' ' + document.documentElement.outerHTML.slice(0, 600)")));
}
const PERMISSIONS = button("^Permissions");
// T3 0.1.18 shows the button only for a mode above Supervised. Supervised sits in the "more" menu.
const MORE = button("^More composer controls");
const MODE = `(${PERMISSIONS}?.getAttribute("aria-label").replace("Permissions: ", "") ?? (${MORE} ? "Supervised" : null))`;
const mode = (tab) => tab.js(MODE);
const waitMode = (tab, label, ms) => tab.until(`${MODE} === "${label}"`, ms);
const ITEMS = '[...document.querySelectorAll("[role=menuitemradio],[role=option],[role=menuitem],[role=radio]")].filter((e) => e.getBoundingClientRect().width)';
const NAME = '((e) => (e.getAttribute("aria-label") || e.innerText.trim()).split("\\n")[0])';
/** Opens the permission menu and returns what it offers. */
async function permissions(tab) {
  if ((await mode(tab)) === "Supervised") {
    const item = '[...document.querySelectorAll("button")].filter((e) => e.innerText.trim() === "Supervised" && e.getBoundingClientRect().width).pop()';
    for (let tries = 1; ; tries += 1) {
      await tab.click(MORE);
      const missing = await tab.click(item, 3000).then(() => null, (error) => error);
      if (!missing) break;
      // Right after another tab was closed the menu sometimes does not stay open, in either client.
      if (tries === 3) throw missing;
      say("  the menu did not stay open, clicking again");
      await dismiss(tab);
    }
  } else await tab.click(PERMISSIONS);
  return tab.until(`(() => { const all = ${ITEMS}.map(${NAME}).filter((name) => /^(Supervised|Auto|Full)/.test(name)); return all.length && all; })()`);
}
async function dismiss(tab) {
  for (let tries = 0; tries < 6 && (await tab.js(`!!${ITEMS}.length || !!document.querySelector("[data-popup-open]")`)); tries += 1) {
    await tab.escape();
    await wait(250);
  }
}
async function offered(tab) {
  const labels = await permissions(tab);
  await dismiss(tab);
  return labels;
}
async function choose(tab, label) {
  await permissions(tab);
  await tab.click(ITEMS + `.find((e) => ${NAME}(e) === ${JSON.stringify(label)})`);
  await waitMode(tab, label, 5000);
  await dismiss(tab);
}
async function write(tab, text) {
  await tab.js(EDITOR + ".focus()");
  await tab.type(text);
  await tab.until(`${EDITOR}.innerText.includes(${JSON.stringify(text)})`);
}
async function attach(tab, file) {
  const { root } = await tab.send("DOM.getDocument");
  const { nodeId } = await tab.send("DOM.querySelector", { nodeId: root.nodeId, selector: "input[type=file]" });
  await tab.send("DOM.setFileInputFiles", { nodeId, files: [file] });
  await tab.until(PREVIEW);
}
const PREVIEW = '[...document.querySelectorAll("form img, [class*=composer] img")].filter((e) => e.naturalWidth && /^(blob|data):/.test(e.src)).length';
const draft = async (tab) => ({ text: (await tab.js(EDITOR + ".innerText")).trim(), images: await tab.js(PREVIEW) });

/** A small picture without a library. */
function picture(file) {
  const zlib = require("node:zlib");
  const word = (value) => { const out = Buffer.alloc(4); out.writeUInt32BE(value); return out; };
  const chunk = (type, data) => { const body = Buffer.concat([Buffer.from(type), data]); return Buffer.concat([word(data.length), body, word(zlib.crc32(body))]); };
  const rows = Buffer.alloc((160 * 3 + 1) * 100, 90);
  for (let y = 0; y < 100; y += 1) rows[y * 481] = 0;
  fs.writeFileSync(file, Buffer.concat([Buffer.from("89504e470d0a1a0a", "hex"), chunk("IHDR", Buffer.concat([word(160), word(100), Buffer.from([8, 2, 0, 0, 0])])), chunk("IDAT", zlib.deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]));
  return file;
}

async function finish(code) {
  say(failures ? failures + " expectation(s) failed" : "all expectations met");
  process.exit(code ?? (failures ? 1 : 0));
}

module.exports = { LAUNCHER, received, sleep, isRunning, flag, boundary, since, picture, signIn, environment, open, client, mode, waitMode, offered, choose, write, attach, draft, PERMISSIONS, ITEMS, PREVIEW, button, randomUUID, withRpc, runs, thread, messages, poll, settledRuns, HOME, LAB, FAKE, OUT, T3, PICKER, wait, say, check, page, query, lines, EDITOR, finish, execFileSync, fs };
