// A message written while an approval waits. T3 declines the approval first, and gives Claude the text as
// the reason. The server is frozen for a moment, so its answer comes after the mode was changed, or its
// answer is lost.
const lib = require("./lib.cjs");
const { say, check, wait, open, write, choose, clear, knownMode, mode, outcome, expectOutcome, pressEnter, received, settledRuns, runs, poll, query, unique, cliOf, fs, LAB } = lib;
const waiting = (id) => query("select runtime_request_id id from orchestration_v2_projection_runtime_requests where thread_id=? and status='pending'", id).length;
const server = () => Number(fs.readFileSync(LAB + "/host.pid", "utf8"));

/** Lets a test drop what the server says, as a connection does that breaks right after a command. */
const LOSE_ANSWERS = `var answersAreLost = false; var sockets = new Set();
window.WebSocket = class extends WebSocket {
  constructor(...args) {
    super(...args);
    sockets.add(this);
    this.addEventListener("message", (event) => { if (answersAreLost) event.stopImmediatePropagation(); });
    this.addEventListener("close", () => sockets.delete(this));
  }
};`;

async function round(tab, title, { lower, newer = "", lost = false }) {
  const cli = cliOf(title);
  const highest = title.endsWith("HOST") ? "Auto" : "Full access";
  const script = lost && (await tab.send("Page.addScriptToEvaluateOnNewDocument", { source: LOSE_ANSWERS }));
  const id = await open(tab, title);
  if (script) await tab.send("Page.removeScriptToEvaluateOnNewDocument", script);
  if ((await knownMode(tab, title)) !== "Supervised") await choose(tab, "Supervised");
  const count = runs(id).length;
  await write(tab, unique("RUNTOOL " + cli));
  await tab.enter();
  await poll("a waiting approval", () => waiting(id));
  await wait(800);
  await choose(tab, highest);
  const words = unique(`${lost ? "answer lost, " : ""}${lower ? "lowered" : "left"}${newer && " and more"} ${cli}`);
  await write(tab, words);
  const boxa = !title.endsWith("HOST");
  // Before a Boxa gets a message the picker asks the server too. Its answer is held here, so that the
  // server freezes after that check and before T3 sends anything. send.cjs has a change during the check.
  if (boxa) {
    const held = () => lib.lines(lib.FAKE + "picker.jsonl").filter((line) => line.held).length;
    const before = held();
    lib.flag("hold-answer", true);
    await tab.enter();
    await poll("the picker's answer", () => held() > before, 20000);
  }
  if (lost) await tab.js("answersAreLost = true");
  else process.kill(server(), "SIGSTOP");
  try {
    if (boxa) lib.flag("hold-answer", false);
    else await tab.enter();
    await wait(1500);
    if (lower) await choose(tab, "Supervised");
    if (newer) {
      await tab.js(`(() => { const editor = ${lib.EDITOR}; editor.focus(); getSelection().selectAllChildren(editor); getSelection().collapseToEnd(); })()`);
      await tab.type(newer);
      await wait(300);
    }
    if (lost) {
      await poll("the text at the CLI", () => received(words).length);
      check(`${title}: still in the draft, the page does not know yet`, (await lib.draft(tab)).text === words);
      await tab.js("answersAreLost = false; for (const socket of sockets) socket.close()");
    }
  } finally {
    if (!lost) process.kill(server(), "SIGCONT");
  }
  await wait(9000);
  const claims = lower && cli === "codex" ? "kept" : "delivered";
  // The text that Claude gets as the reason belongs to the turn that runs in Supervised already.
  const shown = cli === "claude" ? "Supervised" : highest;
  await expectOutcome(tab, title, id, words, claims, { newer, ...(claims === "delivered" && { shown }) });
  check(`${title}: ${lower ? "Supervised" : highest} on screen`, (await mode(tab)) === (lower ? "Supervised" : highest), await mode(tab));
  say("  at the CLI:", JSON.stringify(received(words)), "| draft:", JSON.stringify((await outcome(tab, id, words, { newer })).saw.draft));
  await tab.shot(`pending-${title.replaceAll(" ", "-").toLowerCase()}-${lower ? "lowered" : "left"}${newer && "-more"}${lost ? "-lost" : ""}`);
  if (claims === "kept") {
    await pressEnter(tab);
    await expectOutcome(tab, title, id, words, "delivered", { shown: "Supervised" });
  } else if (newer) {
    await pressEnter(tab);
    await expectOutcome(tab, title, id, newer.trim(), "delivered", { shown: "Supervised" });
  }
  await clear(tab);
  await settledRuns(id, count + 1);
}

const parts = Object.fromEntries(["Claude on HOST", "Codex on HOST", "Claude in Boxa", "Codex in Boxa"].map((title) => [title.replaceAll(" ", "-"), async (tab) => {
  await round(tab, title, { lower: false });
  await round(tab, title, { lower: true });
  if (cliOf(title) === "claude") await round(tab, title, { lower: true, lost: true });
  await round(tab, title, { lower: true, newer: ` and newer ${Date.now()}` });
}]));

lib.runParts("candidate", parts, process.argv.slice(2)).catch((error) => { console.error(error); process.exit(1); });
