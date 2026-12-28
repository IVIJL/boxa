// Projekty over T3 with the picker's own page, the configured look, and the end of the Lab. The browser has
// never seen the Lab. What each click did is read behind the page, at the picker's socket and the launcher.
const lib = require("./lib.cjs");
const { check, wait, open, write, knownMode, turn, poll, sleep, isRunning, atPicker, query, lines, thread, environment, T3, HOME, LAB, FAKE, EDITOR, execFileSync, fs } = lib;
const PICKER = "http://127.0.0.1:39831";
const PANEL = 'document.querySelector("dialog[open] iframe")';
const CONTEXT = '[...document.querySelectorAll("[aria-label]")].find((e) => /^Context: /.test(e.getAttribute("aria-label")) && e.getBoundingClientRect().width)';
const SETTINGS = 'JSON.parse(localStorage.getItem("t3code:client-settings:v1"))';
const root = (name) => `${HOME}/Projekty/${name}`;
/** The picker's own ids, so a click on the wrong Project cannot pass. */
const ids = JSON.parse(execFileSync("python3", ["-IBc", "import sys, json; sys.path[:0] = [sys.argv[1], sys.argv[1] + '/..']; import projects; print(json.dumps({p.name: k for k, p in projects.paths().items()}))", HOME + "/.local/share/boxa/scripts/t3-host-lab"], { encoding: "utf8" }));

/** Runs an expression in a frame of the picker's origin, away from the page's own scripts. */
async function inFrame(tab, path, expression) {
  const { frameTree } = await tab.send("Page.getFrameTree");
  const found = (frameTree.childFrames ?? []).find(({ frame }) => frame.url === PICKER + path);
  if (!found) return undefined;
  const { executionContextId: contextId } = await tab.send("Page.createIsolatedWorld", { frameId: found.frame.id });
  const { result, exceptionDetails } = await tab.send("Runtime.evaluate", { expression, contextId, returnByValue: true, awaitPromise: true });
  if (exceptionDetails) throw Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
  return result.value;
}
async function untilPanel(tab, expression, ms = 20000) {
  const end = Date.now() + ms;
  for (;;) {
    const value = await inFrame(tab, "/", expression).catch(() => undefined);
    if (value) return value;
    if (Date.now() > end) throw Error("not in the panel: " + expression.slice(0, 200) + " | " + (await inFrame(tab, "/", "document.body.innerText").catch(String)));
    await wait(100);
  }
}
/** A real click. The frame covers the whole window, so its coordinates are the page's. */
async function clickPanel(tab, element) {
  const [x, y] = await untilPanel(tab, `(() => {
    const found = ${element};
    if (!found || found.disabled || found.closest("[inert]")) return;
    found.scrollIntoView({ block: "nearest" });
    const box = found.getBoundingClientRect();
    return box.width && [box.x + box.width / 2, box.y + box.height / 2];
  })()`);
  await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
  for (const type of ["mousePressed", "mouseReleased"]) await tab.send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
}
const labelled = (label) => `[...document.querySelectorAll("button")].find((e) => e.getBoundingClientRect().width && (e.getAttribute("aria-label") || e.innerText.trim()) === ${JSON.stringify(label)})`;
const says = (text) => `document.body.innerText.includes(${JSON.stringify(text)})`;

const shortcut = (tab) => tab.key("P", "KeyP", 80, 1 + 8);
const listed = (tab) => untilPanel(tab, 'document.querySelectorAll(".row").length >= 2 && !document.getElementById("quit").disabled');
async function openPanel(tab) {
  await shortcut(tab);
  await tab.until("!!" + PANEL);
  await listed(tab);
}
async function closePanel(tab) {
  await tab.escape();
  // The page forgets the panel a moment after the browser closed it. The shortcut works again from then on.
  await tab.until('!document.querySelector("dialog iframe")', 5000);
}
/** The requests with a body that `act` caused at one path of the picker. */
const asked = (from, path) => atPicker(from).filter((line) => line.path === path && line.body).map(({ body }) => JSON.parse(body));
const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
const expectAsked = (what, from, path, wanted) => check(`${what}: ${path} once, for the right Project`, same(asked(from, path), wanted), asked(from, path));

lib.runParts("candidate", {
  async look(tab) {
    await open(tab, "Claude in Boxa");
    const { persistComposerContextStrip, usageLimitsShowUsed, threadDetailsItems } = await tab.js(SETTINGS);
    check("T3's settings are the Lab preferences", same([persistComposerContextStrip, usageLimitsShowUsed, threadDetailsItems.branch, threadDetailsItems.usage, threadDetailsItems.context], [true, false, true, true, true]), threadDetailsItems);
    await tab.until("!!" + CONTEXT);
    check("the Context row is on screen, with Boxa's Cache row", await tab.js('document.body.innerText.includes("Cache · odhad")'));
    await tab.shot("look");
    const [x, y] = await tab.js(`(() => { const box = ${CONTEXT}.getBoundingClientRect(); return [box.x + box.width / 2, box.y + box.height / 2]; })()`);
    for (const type of ["mousePressed", "mouseReleased"]) await tab.send("Input.dispatchMouseEvent", { type, x, y, button: "right", clickCount: 1 });
    await tab.click('[...document.querySelectorAll("[role=menuitemcheckbox]")].find((e) => e.innerText.trim() === "Context window")');
    await tab.until("!" + CONTEXT);
    await tab.until(`${SETTINGS}.threadDetailsItems.context !== true`);
    await open(tab, "Claude in Boxa");
    await tab.until('document.body.innerText.includes("Projekty")');
    check("a row the user hid stays hidden after a reload", !(await tab.js(CONTEXT + " !== undefined")) && (await tab.js(SETTINGS)).threadDetailsItems.context !== true);
  },

  async panel(tab) {
    await open(tab, "Claude in Boxa");
    await tab.click('document.querySelector("[data-boxa-picker]")');
    await tab.until("!!" + PANEL);
    await listed(tab);
    await tab.shot("projekty");
    await closePanel(tab);
    // T3 itself moves the focus from a clicked button to the composer when its window gets it back.
    await tab.until(`document.activeElement === ${EDITOR}`, 5000);
    await tab.js('document.querySelector("[data-boxa-picker]").focus()');
    await tab.enter();
    await tab.until("!!" + PANEL);
    await listed(tab);
    await closePanel(tab);
    await wait(300);
    check("after a click the composer has the focus, after the keyboard the button", await tab.js('document.activeElement === document.querySelector("[data-boxa-picker]")'));

    await open(tab, "Codex in Boxa");
    await tab.key("b", "KeyB", 66, 2);
    await tab.until('!(document.querySelector("[data-boxa-picker]")?.getBoundingClientRect().right > 0)');
    await write(tab, "koncept");
    await openPanel(tab);
    await closePanel(tab);
    check("after another page and with a collapsed sidebar the shortcut works and the editor has the focus again", await tab.js(`document.activeElement === ${EDITOR} && ${EDITOR}.innerText.trim() === "koncept"`));
    await lib.clear(tab);
    await tab.key("b", "KeyB", 66, 2);

    // Within the page, unlike every other way to a thread in these tests.
    await tab.js("window.samePage = true; 0");
    await tab.click('[...document.querySelectorAll("[data-sidebar=content] *")].find((e) => e.children.length === 0 && e.innerText?.trim() === "Claude default")');
    await tab.until(`location.pathname.endsWith("${thread("Claude default").id}") && !!${EDITOR}`);
    await tab.click('document.querySelector("[data-boxa-picker]")');
    await tab.until("!!" + PANEL);
    await listed(tab);
    await closePanel(tab);
    await openPanel(tab);
    await closePanel(tab);
    check("button and shortcut work after a change of the thread within the page", await tab.js("window.samePage === true"));
  },

  async stranger(tab) {
    const id = await open(tab, "Claude in Boxa");
    await openPanel(tab);
    await tab.js('window.heard = []; addEventListener("message", ({ origin, data }) => data.probe && heard.push(origin + " " + data.probe)); 0');
    const target = { environment: environment(), thread: thread("Codex in Boxa").id };
    const post = (to, probe) => ["close", "quit", "thread"].map((type) => `${to}.postMessage(${JSON.stringify({ type, probe, ...target })}, "*");`).join("");
    await tab.js(post("window", "page") + `
      const other = document.createElement("iframe");
      other.sandbox = "allow-scripts";
      other.srcdoc = ${JSON.stringify(`<script>${post("parent", "sandbox")}</script>`)};
      document.body.append(other); 0`);
    await inFrame(tab, "/bridge", post("parent", "bridge") + "0");
    await tab.until("heard.length === 9");
    const heard = await tab.js("[...new Set(heard)]");
    check("messages of another origin or frame are ignored", heard.length === 3 && (await tab.js("!!" + PANEL)) && (await tab.js("location.pathname")).endsWith(id), heard);
    await closePanel(tab);
  },

  async send(tab) {
    const title = "Claude in Boxa";
    const id = await open(tab, title);
    await turn(tab, title, id, await knownMode(tab, title), "after the panel");
  },

  async control(tab) {
    fs.writeFileSync(root("sample") + "/compose.yaml", "services: {}\n");
    sleep("second");
    await open(tab, "Claude asleep");
    const line = '[...document.querySelectorAll("[role=status]")].find((e) => e.innerText.trim() === "Boxa spí. Spustí se při odeslání zprávy.")';
    await tab.until("!!" + line, 20000);
    check("the sleep notice is the quiet green line", (await tab.js(`getComputedStyle(${line}).backgroundColor`)) === "rgb(25, 62, 54)");
    await tab.shot("asleep");
    await openPanel(tab);
    const from = Date.now();
    const started = lines(FAKE + "launcher.log").length;
    await clickPanel(tab, labelled("Ovládání Boxy second"));
    await clickPanel(tab, labelled("Spustit Boxu"));
    await untilPanel(tab, says("second · Boxa běží."), 90000);
    expectAsked("start", from, "/control", [{ id: ids.second, action: "start" }]);
    const starts = lines(FAKE + "launcher.log").slice(started).filter((entry) => entry[1] === "start");
    check("one Boxa was started, the right one", starts.length === 1 && starts[0][2] === root("second") && isRunning("second"), starts);
    await clickPanel(tab, labelled("Zobrazit worktrees · second"));
    await untilPanel(tab, says("Hlavní checkout"));
    expectAsked("worktrees", from, "/worktrees", [{ id: ids.second }]);
    await closePanel(tab);
    await tab.until("!" + line, 9000);
    check("the thread knows the Boxa runs after closing", true);

    await openPanel(tab);
    const compose = Date.now();
    await clickPanel(tab, labelled("Ovládání Boxy sample"));
    await clickPanel(tab, labelled("Up"));
    await untilPanel(tab, says("sample · Spuštění stacku zadáno."));
    expectAsked("Compose", compose, "/control", [{ id: ids.sample, action: "up" }]);
    await clickPanel(tab, 'document.querySelector(".auto input")');
    await untilPanel(tab, says("Stack se spustí při příštím startu Boxy z T3."));
    expectAsked("Compose at a start", compose, "/auto", [{ id: ids.sample, enabled: true }]);
    const ran = lines(FAKE + "docker.log").filter((entry) => entry[0] * 1000 >= compose && same(entry[1].slice(-3), ["compose", "up", "-d"]));
    check("Compose ran once, in the Boxa of its Project", ran.length === 1 && ran[0][1].includes("a".repeat(64)) && ran[0][1].includes(root("sample")), ran);
    await closePanel(tab);
  },

  async thread(tab) {
    await open(tab, "Claude in Boxa");
    await openPanel(tab);
    const from = Date.now();
    await clickPanel(tab, `document.querySelector('button.open[title="${root("second")}"]')`);
    await tab.until(`!${PANEL} && document.readyState === "complete" && !location.pathname.endsWith("${thread("Claude in Boxa").id}") && !!${EDITOR}`, 60000);
    expectAsked("open", from, "/open", [{ id: ids.second }]);
    const [, at, id] = (await tab.js("location.pathname")).split("/");
    const opened = query("select p.workspace_root root from orchestration_v2_projection_threads t join projection_projects p using(project_id) where t.thread_id=?", id)[0]?.root;
    check("the thread on screen belongs to that Project", at === environment() && opened === root("second"), opened);

    await openPanel(tab);
    const stop = Date.now();
    await clickPanel(tab, labelled("Ovládání Boxy second"));
    await clickPanel(tab, labelled("Zastavit Boxu"));
    await clickPanel(tab, 'document.querySelector("#confirm[open] #accept")');
    await untilPanel(tab, says("second · Boxa zastavena."), 30000);
    const stops = asked(stop, "/control");
    check("stop: asked, then confirmed once, for the right Project", stops.length === 2 && stops.every((body) => body.id === ids.second && body.action === "stop") && !stops[0].confirm && !!stops[1].confirm, stops);
    check("only that Boxa stopped", !isRunning("second") && isRunning("sample"));
    await closePanel(tab);
  },

  async quit(tab) {
    await open(tab, "Claude in Boxa");
    const answers = () => fetch(T3).then(() => true, () => false);
    const pid = fs.readFileSync(LAB + "/host.pid", "utf8");
    await tab.js("window.close = () => (window.askedToClose = true); 0");
    await openPanel(tab);
    const from = Date.now();
    await clickPanel(tab, 'document.getElementById("quit")');
    await clickPanel(tab, 'document.querySelector("#confirm[open] #cancel")');
    await listed(tab);
    check("a cancelled quit ends nothing", same(asked(from, "/quit"), [{}]) && (await answers()) && isRunning("sample") && !(await tab.js("window.askedToClose")));
    await closePanel(tab);

    await openPanel(tab);
    const again = Date.now();
    await clickPanel(tab, 'document.getElementById("quit")');
    await clickPanel(tab, 'document.querySelector("#confirm[open] #accept")');
    await untilPanel(tab, says("T3 Lab je vypnutý"), 60000);
    const quits = asked(again, "/quit");
    check("quit: asked, then confirmed once", quits.length === 2 && !quits[0].confirm && !!quits[1].confirm, quits);
    await poll("the end of the server and the picker", () => !fs.existsSync("/proc/" + pid) || !fs.readFileSync(`/proc/${pid}/cmdline`, "utf8"));
    check("the test's own server and its Boxa ended", !(await answers()) && !isRunning("sample") && !fs.existsSync(LAB + "/host.pid"));
    check("the page was asked to close", await tab.js("window.askedToClose === true"));
    await tab.escape();
    await wait(500);
    check("the final state stays on screen", (await tab.js("!!" + PANEL)) && (await inFrame(tab, "/", says("Hotovo."))));
    await tab.shot("quit");
  },
}, process.argv.slice(2)).catch((error) => { console.error(error); process.exit(1); });
