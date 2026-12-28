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

/** The new tab gets a window of its own, so that it is on screen together with the others. */
async function newWindow() {
  const socket = new WebSocket((await browser("GET", "/json/version")).webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  const answered = new Promise((done) => (socket.onmessage = ({ data }) => done(JSON.parse(data).result.targetId)));
  socket.send(JSON.stringify({ id: 1, method: "Target.createTarget", params: { url: "about:blank", newWindow: true } }));
  const id = await answered;
  socket.close();
  return (await browser("GET", "/json")).find((entry) => entry.id === id);
}

/** Attaches to the first tab or to a new one. */
async function page({ fresh = false, window = false } = {}) {
  const target = window
    ? await newWindow()
    : fresh
      ? await browser("PUT", "/json/new?about:blank")
      : (await browser("GET", "/json")).find((entry) => entry.type === "page");
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  let last = 0;
  let accept = true;
  const calls = new Map();
  const logs = [];
  const listeners = new Map();
  /** Calls `listen` for each event of this name until the returned function is called. */
  const on = (method, listen) => {
    listeners.set(method, (listeners.get(method) ?? new Set()).add(listen));
    return () => listeners.get(method).delete(listen);
  };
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
      void send("Page.handleJavaScriptDialog", { accept });
    }
    for (const listen of listeners.get(method) ?? []) listen(params);
  };
  for (const domain of ["Runtime", "Page", "Log", "Network"]) await send(domain + ".enable");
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
  const setWindow = async (windowState) => {
    const { windowId } = await send("Browser.getWindowForTarget");
    await send("Browser.setWindowBounds", { windowId, bounds: { windowState } });
  };
  const self = {
    /** What the page's own questions are answered with from now on. */
    answer: (next) => { accept = next; },
    minimize: () => setWindow("minimized"),
    restore: () => setWindow("normal"),
    send, on, js, until, key, click, logs, target,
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
    close: async () => {
      socket.close();
      if (fresh || window) await fetch("http://127.0.0.1:9222/json/close/" + target.id);
    },
  };
  return self;
}

const query = (sql, ...values) => {
  const db = new DatabaseSync(LAB + "/data/userdata/statev2.sqlite", { readOnly: true, timeout: 3000 });
  try { return db.prepare(sql).all(...values); } finally { db.close(); }
};
const lines = (file) => (fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map((line) => JSON.parse(line)) : []);

const codexMode = ({ approvalPolicy, sandboxPolicy, approvalsReviewer }) => `${JSON.stringify(approvalPolicy).replaceAll('"', "")}/${sandboxPolicy.type}/${approvalsReviewer}`;
/** Every turn that reached a real CLI, with the permission it was really given. `key` is its own place. */
function turnsAtCli() {
  const found = [];
  for (const name of fs.readdirSync(FAKE + "stdin").filter((file) => file.endsWith(".in")).sort()) {
    const [cli, where] = name.split(".");
    const started = fs.readFileSync(FAKE + "stdin/" + name.replace(/in$/, "args"), "utf8");
    if (started.includes("--no-session-persistence")) continue; // titles and probes, not turns
    let mode = /--permission-mode=(\S+)/.exec(started)?.[1] ?? "default";
    const threads = {}; // one Codex serves many
    for (const [number, line] of fs.readFileSync(FAKE + "stdin/" + name, "utf8").split("\n").entries()) {
      let entry;
      try { entry = JSON.parse(line); } catch { continue; }
      if (entry.request?.subtype === "set_permission_mode") mode = entry.request.mode;
      let content, as;
      if (cli === "claude") {
        // Claude gets a message that declines a waiting approval as the reason of the refusal.
        const reason = entry.type === "control_response" && entry.response?.response?.behavior === "deny" && entry.response.response.message;
        content = reason || (entry.type === "user" && entry.message?.content);
        if (reason) as = "refusal";
      } else if (/^turn\/(start|steer)$/.test(entry.method)) {
        const { threadId, input } = entry.params;
        if (entry.method === "turn/start") threads[threadId] = codexMode(entry.params);
        else as = "steer"; // it carries no permission and runs in that of its turn
        mode = threads[threadId];
        content = input;
      } else if (entry.method === "thread/compact/start") {
        mode = threads[entry.params.threadId];
        content = "/compact";
      }
      if (!content) continue;
      const images = Array.isArray(content) ? content.filter((part) => /image/i.test(part.type)).length : 0;
      found.push({ key: name + ":" + number, cli, where, mode, images, ...(as ? { as } : {}), text: JSON.stringify(content) });
    }
  }
  return found;
}
/** Those with this text. */
const received = (text) => turnsAtCli().filter((turn) => turn.text.includes(text)).map(({ text: _, key: _key, ...turn }) => turn);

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

/** The picker is a process of its own. A new one knows nothing that the last one had checked. */
const stopPicker = () => execFileSync("pkill", ["-f", "launch.py --picker"]);
const startPicker = () => execFileSync("python3", ["-IBc", "import sys; sys.path[:0] = [sys.argv[1], sys.argv[1] + '/..']; import picker; picker.start()", HOME + "/.local/share/boxa/scripts/t3-host-lab"]);
/** Everything the picker saw since `from`, in milliseconds. */
const atPicker = (from) => lines(FAKE + "picker.jsonl").filter((line) => line.t * 1000 >= from);
const statusRequests = (from) => atPicker(from).filter((line) => line.path === "/sleep" && line.body);
const preheats = (from) => statusRequests(from).filter((line) => JSON.parse(line.body).preheat === true);

/** Resolves to the moment when a real CLI got this text as a turn. Call it before the send. */
function arrival(text, ms = 60000) {
  const directory = FAKE + "stdin/";
  const read = new Map(fs.readdirSync(directory).map((name) => [name, { at: fs.statSync(directory + name).size, tail: "" }]));
  return new Promise((done, fail) => {
    const finish = (settle, value) => { watcher.close(); clearTimeout(timer); settle(value); };
    const timer = setTimeout(() => finish(fail, Error("no CLI got: " + text)), ms);
    const watcher = fs.watch(directory, (_, name) => {
      if (!name?.endsWith(".in") || fs.readFileSync(directory + name.replace(/in$/, "args"), "utf8").includes("--no-session-persistence")) return;
      const now = Date.now();
      const file = read.get(name) ?? { at: 0, tail: "" };
      const handle = fs.openSync(directory + name);
      const fresh = Buffer.alloc(Math.max(0, fs.fstatSync(handle).size - file.at));
      file.at += fs.readSync(handle, fresh, 0, fresh.length, file.at);
      fs.closeSync(handle);
      file.tail = (file.tail + fresh.toString("latin1")).slice(-200000);
      read.set(name, file);
      if (file.tail.includes(text)) finish(done, now);
    });
  });
}

/** A new empty thread like the one named `like`. */
async function createThread(title, like) {
  const { project, payload } = thread(like);
  const threadId = randomUUID();
  await withRpc((_, dispatch) => dispatch({ type: "thread.create", createdBy: "user", creationSource: "web", threadId, projectId: project, title, modelSelection: JSON.parse(payload).modelSelection, runtimeMode: "approval-required", interactionMode: "default", branch: null, worktreePath: null }));
  await poll(title, () => thread(title));
  return threadId;
}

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
  const item = '[...document.querySelectorAll("button")].filter((e) => e.innerText.trim() === "Supervised" && e.getBoundingClientRect().width).pop()';
  for (let tries = 1; ; tries += 1) {
    // Read again each time: a page just loaded shows Supervised until the picker has answered.
    const lowest = (await mode(tab)) === "Supervised";
    const opened = lowest ? tab.click(MORE).then(() => tab.click(item, 3000)) : tab.click(PERMISSIONS, 3000);
    let missing;
    const labels = await opened.then(() => tab.until(`(() => { const all = ${ITEMS}.map(${NAME}).filter((name) => /^(Supervised|Auto|Full)/.test(name)); return all.length && all; })()`, 3000)).catch((error) => void (missing = error));
    if (labels) return labels;
    // Right after another tab was closed the menu sometimes does not stay open, in either client.
    if (tries === 4) throw missing;
    say("  the menu did not stay open, clicking again");
    await dismiss(tab);
  }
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

/** What the real CLI must have been started with for a mode on screen. */
const AT_CLI = {
  claude: { Supervised: /^default$/, Auto: /^auto$/, "Full access": /^bypassPermissions$/ },
  codex: { Supervised: /^untrusted\/readOnly\/user$/, Auto: /^on-request\/workspaceWrite\//, "Full access": /\/dangerFullAccess\/user$/ },
};
const cliOf = (title) => title.split(" ")[0].toLowerCase();
const unique = (words) => `${words} ${Date.now()}`;

/**
 * The mode on screen once the page knows this Project. Before that every thread shows Supervised, so a
 * test that only reads the button would pass without any choice having been kept.
 */
async function knownMode(tab, title) {
  const highest = title.endsWith("HOST") ? "Auto" : "Full access";
  const end = Date.now() + 25000;
  for (;;) {
    if ((await offered(tab)).includes(highest)) return mode(tab);
    if (Date.now() > end) throw Error(`${title} never offered ${highest}`);
    await wait(500);
  }
}

/**
 * The only two ways a send may end. "kept": the text is nowhere behind the page and still in the draft
 * with every picture. "delivered": one message, one CLI got it with every picture, and the draft has
 * neither. `newer` is what the user typed after the send, and must be there in both.
 */
async function outcome(tab, id, words, { images = 0, newer = "" } = {}) {
  const at = received(words);
  const stored = messages(id).filter((message) => message.text.includes(words)).length;
  const { text, images: shown } = await draft(tab);
  const saw = { atCli: at, stored, draft: text, images: shown, ...(newer && { newer }) };
  const count = text.split(words).length - 1;
  if (at.length === 0 && stored === 0 && count === 1 && shown === images && text.endsWith(words + newer)) return { state: "kept", saw };
  if (at.length === 1 && stored === 1 && at[0].images === images && count === 0 && shown === 0 && text === newer.trim()) return { state: "delivered", turn: at[0], saw };
  return { state: "NEITHER", saw };
}

/** Checks the end of a send, and for a delivered one that the CLI ran in `shown`, the mode on screen. */
async function expectOutcome(tab, title, id, words, wanted, { shown, ...rest } = {}) {
  // A second delivery or a late change of the draft would come within this time.
  if (wanted === "delivered") await poll(words + " at a CLI", () => received(words).length, 60000).catch(() => {});
  await wait(3500);
  const { state, turn, saw } = await outcome(tab, id, words, rest);
  const right = state === wanted && (wanted === "kept" || AT_CLI[cliOf(title)][shown].test(turn.mode));
  return check(`${title}: ${wanted}${shown ? " in " + shown : ""} | ${words.replace(/ \d+$/, "")}`, right, right ? turn?.mode : { state, ...saw });
}

/** Writes a message, sends it and checks that the CLI got the mode that was on screen. */
async function turn(tab, title, id, shown, what = "turn") {
  check(`${title}: ${shown} on screen before a send`, (await mode(tab)) === shown, await mode(tab));
  const words = unique(what);
  const count = runs(id).length;
  await write(tab, words);
  await tab.enter();
  await expectOutcome(tab, title, id, words, "delivered", { shown });
  await settledRuns(id, count + 1);
  check(`${title}: still ${shown} after it`, (await mode(tab)) === shown, await mode(tab));
}

const NOTICE = 'document.body.innerText.includes("Boxa spí")';
async function pressEnter(tab) {
  await tab.js(EDITOR + ".focus()");
  await tab.enter();
}
/** Removes text and pictures, so that a failed case does not reach the next one. */
async function clear(tab) {
  await tab.js(EDITOR + ".focus()");
  await tab.key("a", "KeyA", 65, 2);
  await tab.key("Backspace", "Backspace", 8);
  for (let left = await tab.js(PREVIEW); left > 0; left -= 1) {
    await tab.click('[...document.querySelectorAll("button")].find((e) => /^Remove/.test(e.getAttribute("aria-label") || ""))', 2000).catch(() => {});
  }
}

/** Runs the named parts, each after the same start, and fails the step if one of them did. */
async function runParts(kind, parts, names, { attached = false } = {}) {
  const tab = await page();
  await tab.send("Page.bringToFront");
  if (!attached) await signIn(tab);
  if (!check(kind + " client served", (await client(tab)) === kind, await client(tab))) return finish();
  for (const name of names) {
    say("## " + name);
    try {
      await parts[name](tab);
    } catch (error) {
      check(name, false, error.stack.split("\n").slice(0, 3).join(" "));
      await tab.shot("error-" + name).catch(() => {});
    }
    for (const each of ["hold", "hold-ps", "hold-answer", "fail", "stranger", "hold-turn"]) flag(each, false);
  }
  const problems = [...new Set(tab.logs)].filter((line) => !/favicon|Blocked autofocusing/.test(line));
  say("errors in the browser's console:", JSON.stringify(problems.slice(0, 8)));
  await finish();
}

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

module.exports = { finish, turnsAtCli, AT_CLI, ITEMS, NAME, stopPicker, startPicker, atPicker, statusRequests, preheats, arrival, createThread, MODE, T3, environment, LAUNCHER, received, sleep, isRunning, flag, boundary, since, picture, open, client, mode, waitMode, permissions, dismiss, offered, choose, write, attach, draft, PERMISSIONS, button, NOTICE, cliOf, unique, knownMode, outcome, expectOutcome, turn, pressEnter, clear, runParts, randomUUID, withRpc, runs, thread, messages, poll, settledRuns, HOME, LAB, FAKE, OUT, wait, say, check, page, query, lines, EDITOR, execFileSync, fs };
