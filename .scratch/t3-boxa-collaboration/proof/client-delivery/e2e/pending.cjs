// Permissions lowered while T3 itself still waits, after Boxa's check: the message declines a waiting
// approval first, and the server is frozen for a moment so that the answer comes late.
//   pending.cjs KIND
const lib = require("./lib.cjs");
const { page, say, check, wait, finish, open, write, received, runs, poll, query, fs, LAB, FAKE } = lib;
const kind = process.argv[2];
const text = (words) => `${words} ${Date.now()}`;
const waiting = (id) => query("select runtime_request_id id from orchestration_v2_projection_runtime_requests where thread_id=? and status='pending'", id).length;
const server = () => Number(fs.readFileSync(LAB + "/host.pid", "utf8"));

async function round(tab, title, lower) {
  const cli = title.split(" ")[0].toLowerCase();
  const id = await open(tab, title);
  await wait(3000);
  if ((await lib.mode(tab)) !== "Supervised") await lib.choose(tab, "Supervised");
  await write(tab, text("RUNTOOL " + cli));
  await tab.enter();
  await poll("a waiting approval", () => waiting(id));
  await wait(800);
  await lib.choose(tab, "Auto");
  const words = text(lower ? "lowered " + cli : "kept " + cli);
  const calls = lib.lines(FAKE + "picker.jsonl").length;
  await write(tab, words);
  process.kill(server(), "SIGSTOP");
  await tab.enter();
  await wait(1500);
  if (lower) await lib.choose(tab, "Supervised");
  const shown = await lib.mode(tab);
  process.kill(server(), "SIGCONT");
  await wait(9000);
  const turns = received(words);
  const kept = (await lib.draft(tab)).text.includes(words);
  say(`  ${kind}, ${title}, ${lower ? "lowered to" : "left in"} ${shown}: approvals still waiting ${waiting(id)}, at the CLI ${JSON.stringify(turns.map((turn) => (turn.as ? turn.as + " in " : "turn in ") + turn.mode))}, draft kept ${kept}, stored mode ${lib.thread(title).mode}, picker lines +${lib.lines(FAKE + "picker.jsonl").length - calls}`);
  await tab.shot(`pending-${kind}-${cli}-${lower ? "lowered" : "kept"}`);
  const low = (turn) => /^(default|untrusted)/.test(turn.mode);
  // T3 gives Claude the text as the reason of the refusal, inside the turn that already runs in Supervised.
  if (!lower) return check("control: without lowering the text arrives once, " + (cli === "claude" ? "as the refusal" : "as a turn in Auto"), turns.length === 1 && low(turns[0]) === (cli === "claude"));
  if (kind === "candidate") check("nothing goes out in the higher mode", turns.every(low) && kept);
  else say(turns.every(low) ? "  OBSERVED: not sent in Auto" : "  OBSERVED: today's Lab sent it in Auto with Supervised on screen");
  if (kept && turns.length) say("  OBSERVED: the text arrived and is still in the draft too");
  if (kept) { // leave no draft behind
    await tab.js(lib.EDITOR + ".focus()");
    await tab.key("a", "KeyA", 65, 2);
    await tab.key("Backspace", "Backspace", 8);
  }
}

(async () => {
  const tab = await page();
  await lib.signIn(tab);
  check(kind + " served", (await lib.client(tab)) === kind);
  for (const title of ["Claude on HOST", "Codex on HOST"]) {
    for (const lower of [false, true]) {
      try {
        await round(tab, title, lower);
      } catch (error) {
        try { process.kill(server(), "SIGCONT"); } catch { /* it is gone */ }
        check(title, false, error.message);
        await tab.shot("error-pending");
      }
      for (const run of runs(lib.thread(title).id)) if (!run.done) say("  unfinished run", run.status);
    }
  }
  await finish();
})().catch((error) => { console.error(error); process.exit(1); });
