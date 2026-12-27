// The same actions in either client, for the table of differences. It judges nothing.
//   differ.cjs KIND
const lib = require("./lib.cjs");
const { page, say, wait, open, write, received, sleep, isRunning, flag, boundary, since, runs, settledRuns, thread, lines, fs, execFileSync, FAKE, PICKER, EDITOR } = lib;
const kind = process.argv[2];
let stopped = 0;
const beginning = lines(FAKE + "picker.jsonl").length;
const text = (words) => `${words} ${Date.now()}`;
const see = (what, value) => say(`SEE ${kind.padEnd(9)} ${what}: ${typeof value === "string" ? value : JSON.stringify(value)}`);
const visible = async (tab, pattern) => (await tab.text()).split("\n").map((line) => line.trim()).filter((line) => pattern.test(line)).slice(0, 4);
const picker = () => lines(FAKE + "picker.jsonl");
const pickerPid = () => execFileSync("pgrep", ["-f", "launch.py --picker"], { encoding: "utf8" }).trim().split("\n").map(Number);

const parts = {
  /** boxa-lab.js: the Projects button, its shortcut, and the panel behind them. */
  async sidebar(tab) {
    await open(tab, "Claude in Boxa");
    see("Projects button in the sidebar", await tab.js('document.querySelectorAll("[data-boxa-picker]").length'));
    await tab.key("P", "KeyP", 80, 1 | 8);
    await wait(2000);
    const frame = 'document.querySelector("dialog iframe")?.src ?? null';
    see("Alt+Shift+P opens", await tab.js(frame));
    if (await tab.js(frame)) await tab.shot("projects-panel");
    await tab.go(PICKER + "/");
    await wait(2500);
    see("the panel at its own address", await visible(tab, /sample|second|Vypnout|Spustit|Zastavit/));
  },

  /** seedAppearance: a browser that never saw this Lab. */
  async appearance(tab) {
    const { webSocketDebuggerUrl } = await (await fetch("http://127.0.0.1:9222/json/version")).json();
    const whole = await page({ socketUrl: webSocketDebuggerUrl });
    const { browserContextId } = await whole.send("Target.createBrowserContext");
    const { targetId } = await whole.send("Target.createTarget", { url: "about:blank", browserContextId });
    const fresh = await page({ id: targetId });
    await lib.signIn(fresh);
    await open(fresh, "Claude in Boxa");
    const stored = JSON.parse((await fresh.js('localStorage.getItem("t3code:client-settings:v1")')) ?? "{}");
    see("settings a new browser starts with", { persistComposerContextStrip: stored.persistComposerContextStrip, usageLimitsShowUsed: stored.usageLimitsShowUsed, threadDetailsItems: stored.threadDetailsItems });
    see("rows in Thread details", await visible(fresh, /^(Limits|Context|Cache|master)/));
    await fresh.detach();
    await whole.send("Target.disposeBrowserContext", { browserContextId });
    await whole.detach();
  },

  /** How long a lower choice lasts. */
  async mode(tab) {
    const id = await open(tab, "Claude in Boxa");
    await lib.waitMode(tab, "Full access", 20000);
    see("Boxa offers", await lib.offered(tab));
    await lib.choose(tab, "Supervised");
    let words = text("mode one");
    const turn = async () => {
      const count = runs(id).length;
      await write(tab, words);
      await tab.enter();
      await settledRuns(id, count + 1);
      await wait(1500);
      return received(words).map((entry) => entry.mode).join();
    };
    see("Boxa, Supervised chosen, turn ran in", await turn());
    see("Boxa, mode on screen after that turn", await lib.mode(tab));
    words = text("mode two");
    see("Boxa, the next turn ran in", await turn());
    if ((await lib.mode(tab)) !== "Supervised") await lib.choose(tab, "Supervised");
    await tab.reload();
    await wait(6000);
    see("Boxa, Supervised chosen, after a reload", await lib.mode(tab));
    await open(tab, "Codex in Boxa");
    await open(tab, "Claude in Boxa", { ready: 4000 });
    see("Boxa, Supervised chosen, after a visit to another thread", await lib.mode(tab));
    let other = await page({ fresh: true });
    await open(other, "Claude in Boxa", { ready: 6000 });
    see("Boxa, Supervised chosen, in a new tab", await lib.mode(other));
    await other.close();
    await tab.send("Page.bringToFront");
    if ((await lib.mode(tab)) !== "Full access") await lib.choose(tab, "Full access");
    await open(tab, "Claude on HOST");
    await wait(4000);
    if ((await lib.mode(tab)) !== "Supervised") await lib.choose(tab, "Supervised");
    await tab.reload();
    await wait(6000);
    see("HOST, Supervised chosen, after a reload", await lib.mode(tab));
    other = await page({ fresh: true });
    await open(other, "Claude on HOST", { ready: 6000 });
    see("HOST, Supervised chosen, in a new tab", await lib.mode(other));
    await other.close();
    await tab.send("Page.bringToFront");
    await lib.choose(tab, "Auto");
    await tab.reload();
    await wait(6000);
    see("HOST, Auto chosen, after a reload", await lib.mode(tab));
  },

  /** The same for a thread that starts with this message. */
  async first(tab) {
    await open(tab, "Claude in Boxa");
    await tab.click(lib.button("^New thread in sample"));
    await tab.until('location.pathname.startsWith("/draft/")');
    await wait(5000);
    see("new thread starts in", await lib.mode(tab));
    await lib.choose(tab, "Supervised");
    const words = [text("newborn one"), text("newborn two")];
    for (const each of words) {
      await write(tab, each);
      await tab.enter();
      await lib.poll("the turn", () => received(each).length);
      await wait(6000);
      see(`new thread, Supervised chosen once, turn ${1 + words.indexOf(each)} ran in`, received(each).map((entry) => `${entry.cli} ${entry.mode}`));
      see("  and the screen shows", await lib.mode(tab));
    }
  },

  /** What the picker is asked while a user only types, and what the first send then waits for. */
  async preheat(tab) {
    const id = await open(tab, "Codex in Boxa");
    const from = picker().length;
    await wait(8000);
    const asked = picker().slice(from).filter((line) => line.path === "/sleep" && line.body);
    const all = picker().slice(beginning).filter((line) => line.path === "/sleep" && line.body);
    see("status requests with a preheat hint in this step", all.filter((line) => /preheat/.test(line.body)).length + " of " + all.length + ", last 8 s " + asked.length);
    const count = runs(id).length;
    const before = picker().length;
    await write(tab, text("first send"));
    await tab.enter();
    await settledRuns(id, count + 1);
    const [asks, answered] = picker().slice(before).filter((line) => line.path === "/wake");
    see("first send to a running Boxa waited for /wake", Math.round((answered.t - asks.t) * 1000) + " ms");
  },

  /** The notice, and what opening a terminal or running a command from the chat does. */
  async sleeping(tab) {
    sleep("second");
    await open(tab, "Claude asleep");
    await tab.until('/Boxa spí|Boxa is asleep/.test(document.body.innerText)', 20000);
    see("sleep notice", await visible(tab, /Boxa spí|Boxa is asleep/));
    see("buttons on the notice", await tab.js('[...document.querySelectorAll("button")].map((e) => e.getAttribute("aria-label") || "").filter((name) => /provider (status|error)|^Refresh|^Dismiss/.test(name))'));
    await tab.shot("notice-" + kind, { x: 256, y: 0, width: 1344, height: 190 });
    tab.logs.length = 0;
    fs.rmSync(FAKE + "term.txt", { force: true });
    // The cursor in a terminal. Without it, typing would go into the message.
    const focused = '!!document.activeElement?.closest(".xterm, [class*=terminal], [data-terminal-id]")';
    await tab.click(lib.button("^Toggle terminal drawer"));
    await wait(1200);
    see("terminal of a sleeping Boxa, after 1 s", await visible(tab, /not running|exited|closed|Spouštím|Ověřuji|terminal/i));
    await tab.shot("terminal-" + kind);
    await wait(5000);
    see("terminal of a sleeping Boxa, question", tab.logs.filter((line) => line.startsWith("dialog")));
    see("terminal of a sleeping Boxa, after 6 s", { boxaRuns: isRunning("second"), terminalHasTheCursor: await tab.js(focused) });
    if (await tab.js(focused)) {
      await tab.type("echo term-$BOX >> /home/tester/fake/term.txt");
      await tab.enter();
      await wait(2500);
      see("terminal of a sleeping Boxa, a command ran in", fs.existsSync(FAKE + "term.txt") ? fs.readFileSync(FAKE + "term.txt", "utf8").trim() : "nothing");
      await tab.click(lib.button("^Toggle terminal drawer"));
    }
    const calls = picker().length;
    await tab.js(EDITOR + ".focus()");
    await tab.key("j", "KeyJ", 74, 1 | 2);
    await wait(2500);
    see("Ctrl+Alt+J asks the picker for a terminal tab", picker().slice(calls).filter((line) => line.path === "/control" && line.body).map((line) => JSON.parse(line.body).step));
    see("Ctrl+Alt+J message", await visible(tab, /WezTerm|Terminál/));
  },

  /** The arrow on a shell block in an answer. */
  async command(tab) {
    fs.rmSync(FAKE + "chat.txt", { force: true });
    sleep("second", false);
    const claude = await open(tab, "Claude asleep");
    const count = runs(claude).length;
    await write(tab, text("CODEBLOCK"));
    await tab.enter();
    await settledRuns(claude, count + 1);
    await wait(1500);
    const labels = await tab.js('[...document.querySelectorAll("button")].map((e) => e.getAttribute("aria-label") || e.title || "").filter((name) => /run|terminal/i.test(name))');
    see("buttons for a shell block", labels);
    const run = '[...document.querySelectorAll("button")].filter((e) => /^run/i.test(e.getAttribute("aria-label") || e.title || "") && e.closest("[class*=code],pre,figure,[data-code-block],div")).pop()';
    const once = async (label) => {
      tab.logs.length = 0;
      fs.rmSync(FAKE + "chat.txt", { force: true });
      await tab.click(run, 4000);
      await wait(7000);
      see(label, { question: tab.logs.filter((line) => line.startsWith("dialog")).length, ran: fs.existsSync(FAKE + "chat.txt") ? fs.readFileSync(FAKE + "chat.txt", "utf8").trim().split("\n") : "nothing", boxa: isRunning("second") });
    };
    await once("shell block, running Boxa");
    await tab.shot("command-" + kind);
    sleep("second");
    await tab.reload();
    await wait(4000);
    await tab.until('/Boxa spí|Boxa is asleep/.test(document.body.innerText)', 20000);
    await once("shell block, sleeping Boxa");
  },

  /** The picker dies while the page is open, then comes back. */
  async outage(tab) {
    sleep("second", false);
    await open(tab, "Claude on HOST");
    await wait(4000);
    see("HOST mode with the picker", await lib.mode(tab));
    for (const pid of pickerPid()) process.kill(pid, "SIGTERM");
    const down = Date.now();
    await lib.waitMode(tab, "Supervised", 25000).then(() => see("HOST default falls to Supervised after", Math.round((Date.now() - down) / 1000) + " s"), () => see("HOST mode 25 s without the picker", "still Auto"));
    const host = thread("Claude on HOST").id;
    let words = text("outage host");
    let before = boundary(host, words);
    await write(tab, words);
    await tab.enter();
    await wait(9000);
    see("HOST send without the picker", { ...since(before, boundary(host, words)), mode: received(words).map((entry) => entry.mode).join(), message: await visible(tab, /nespojilo|not available|neodpov/) });
    const boxa = await open(tab, "Claude in Boxa");
    await wait(8000);
    see("Boxa mode without the picker", await lib.mode(tab));
    words = text("outage boxa");
    before = boundary(boxa, words);
    await write(tab, words);
    await tab.enter();
    await wait(9000);
    see("Boxa send without the picker", { turns: since(before, boundary(boxa, words)).turns, draftKept: (await lib.draft(tab)).text.includes(words), message: await visible(tab, /nespojilo|not available|neodpov/) });
    execFileSync("python3", ["-IBc", "import sys; sys.path[:0] = [sys.argv[1], sys.argv[1] + '/..']; import picker; picker.start()", lib.HOME + "/.local/share/boxa/scripts/t3-host-lab"]);
    const up = Date.now();
    await lib.waitMode(tab, "Full access", 40000).then(() => see("Boxa mode back after the picker's return", Math.round((Date.now() - up) / 1000) + " s"), () => see("Boxa mode 40 s after the picker's return", "still lower"));
    await tab.js(EDITOR + ".focus()");
    await tab.enter();
    await settledRuns(boxa, before.turns + 1, 20000).catch(() => {});
    see("the same draft sent again", { ...since(before, boundary(boxa, words)), mode: received(words).map((entry) => entry.mode).join() });
  },

  /** The Lab restarts while the page is open, and a message is sent while it is down. */
  async reconnect(tab) {
    const start = kind === "compiled" ? lib.LAUNCHER : __dirname + "/start.py";
    for (const title of ["Claude in Boxa", "Claude on HOST"]) {
      const id = await open(tab, title);
      await wait(5000);
      const shown = await lib.mode(tab);
      const words = text("restart " + title);
      const before = boundary(id, words);
      await write(tab, words);
      execFileSync("python3", ["-IB", lib.LAUNCHER, "--stop"]);
      await wait(1500);
      await tab.enter();
      await wait(8000);
      see(`${title} (${shown}), sent while the Lab is down`, { draftOnScreen: (await lib.draft(tab)).text.includes(words), mode: await lib.mode(tab), message: await visible(tab, /reconnect|disconnect|offline|unavailable|not available|Prostředí|not sent|nespojilo|neodpov|neodeslána/i) });
      await tab.shot(`down-${kind}-${title.split(" ").pop().toLowerCase()}`);
      execFileSync("python3", ["-IB", start, "--json"]);
      await wait(20000);
      const kept = (await lib.draft(tab)).text.includes(words);
      see(`${title}, 20 s after the restart`, { ...since(before, boundary(id, words)), mode: received(words).map((entry) => entry.mode).join(), draftKept: kept, shown: await lib.mode(tab) });
      if (kept) {
        await tab.js(EDITOR + ".focus()");
        await tab.enter();
        await settledRuns(id, before.turns + 1, 20000).catch(() => {});
        see(`${title}, sent again without a reload`, { ...since(before, boundary(id, words)), mode: received(words).map((entry) => entry.mode).join() });
      }
    }
  },
};

(async () => {
  const tab = await page();
  await lib.signIn(tab);
  if ((await lib.client(tab)) !== kind) throw Error("served " + (await lib.client(tab)));
  for (const part of process.argv.slice(3)) {
    say("## " + part);
    try {
      await parts[part](tab);
    } catch (error) {
      stopped = 1;
      see(part + " STOPPED", error.message);
      await tab.shot("error-" + part + "-" + kind);
    }
    flag("hold", false);
  }
  say("problems in the browser:", JSON.stringify([...new Set(tab.logs)].slice(0, 6)));
  process.exit(stopped);
})().catch((error) => { console.error(error); process.exit(1); });
