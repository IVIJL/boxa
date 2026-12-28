// The preparation of models in the background: how often it is asked for, and what it never does.
//   preheat.cjs PART...
const lib = require("./lib.cjs");
const { say, check, wait, poll, open, write, waitMode, expectOutcome, sleep, flag, boundary, since, unique, atPicker, statusRequests, preheats, NOTICE, FAKE, fs } = lib;
const NOTHING = { wakeRequests: 0, starts: 0, turns: 0, messages: 0, received: 0 };
const modelRequests = (from) => lib.lines(FAKE + "api.log").filter((line) => line.api && line.t * 1000 >= from);
const looks = (from, kind) => atPicker(from).filter((line) => line.ready === kind && "code" in line);
const gaps = (all) => all.slice(1).map((line, index) => Math.round((line.t - all[index].t) * 10) / 10);
const wellSpaced = (all) => gaps(all).every((seconds) => seconds > 39);

/** Another container of the same Project under the same name, as after `boxa rebuild`. */
function replace(name) {
  sleep(name);
  const boxes = JSON.parse(fs.readFileSync(FAKE + "boxes.json"));
  const old = boxes["boxa-" + name].id;
  boxes["boxa-" + name] = { ...boxes["boxa-" + name], id: lib.randomUUID().replaceAll("-", "").repeat(2), running: true };
  fs.writeFileSync(FAKE + "boxes.json", JSON.stringify(boxes));
  say("  replaced", old.slice(0, 8), "by", boxes["boxa-" + name].id.slice(0, 8));
}

/** Types a word into every tab each five seconds. */
async function typing(tabs, seconds, word) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await wait(5000)) {
    for (const tab of tabs) {
      await tab.js(lib.EDITOR + ".focus()");
      await tab.type(word + " ");
    }
  }
}

/** Reading and typing while the Project's Boxa sleeps. */
async function asleep(tab, seconds, preparations) {
  sleep("second");
  await tab.go("about:blank");
  await wait(6000);
  const from = Date.now();
  const id = await open(tab, "Claude asleep");
  await tab.until(NOTICE, 20000);
  const word = "secretdraft" + from;
  const before = boundary(id, word);
  await typing([tab], seconds, word);
  const did = since(before, boundary(id, word));
  check("nothing woke, started, sent or received", JSON.stringify(did) === JSON.stringify(NOTHING), did);
  check("no model was asked", modelRequests(from).length === 0, modelRequests(from).map((line) => line.text));
  check("the Boxa still sleeps", !lib.isRunning("second"));
  check("the draft holds the text", (await lib.draft(tab)).text.includes(word));
  const asked = preheats(from);
  // On opening, after 40 and after 80 seconds. Without a sign of use it would end after one minute.
  check(`${preparations} preparations in ${seconds} seconds`, asked.length === preparations && wellSpaced(asked), gaps(asked));
  const bodies = [...new Set(atPicker(from).flatMap((line) => line.body ?? []))].map((body) => JSON.stringify(JSON.parse(body))).sort();
  check("the picker got the flag and nothing else", JSON.stringify(bodies) === JSON.stringify(['{"preheat":true}', "{}"]), bodies);
  const log = ["picker.jsonl", "api.log", "launcher.log", "docker.log"].filter((name) => fs.existsSync(FAKE + name) && fs.readFileSync(FAKE + name, "utf8").includes(word));
  check("the text is in no log behind the page", log.length === 0, log);
  await lib.clear(tab);
}

const parts = {
  /** Reading and typing for longer than a minute while the Project's Boxa sleeps. */
  asleep: (tab) => asleep(tab, 90, 3),
  opening: (tab) => asleep(tab, 15, 1),

  /** Three windows side by side, then all of them hidden. */
  async tabs(tab) {
    await tab.go("about:blank");
    lib.stopPicker(); // it would not look again at what it checked a moment ago
    lib.startPicker();
    await wait(6000);
    const opened = Date.now();
    const tabs = [tab, await lib.page({ window: true }), await lib.page({ window: true })];
    await Promise.all(tabs.map((each) => open(each, "Claude default")));
    check("every window is visible", (await Promise.all(tabs.map((each) => each.js("!document.hidden")))).every(Boolean));
    await poll("a finished preparation", () => looks(opened, "preheat").length);
    // Within the same moment one tab cannot see yet that another one asked. The picker does it once.
    check("opened together they cause one look at the T3 server", preheats(opened).length <= 3 && looks(opened, "preheat").length === 1, gaps(preheats(opened)));
    const together = preheats(opened).at(-1);
    await typing(tabs, 90, "tabs");
    const asked = preheats(together.t * 1000);
    check("then they ask as often as one", asked.length === 3 && wellSpaced(asked), gaps(asked));
    check("while all three asked for the state", statusRequests(opened).length > 20, statusRequests(opened).length);
    check("one look for each time", looks(opened, "preheat").length === asked.length, looks(opened, "preheat").length);

    for (const each of tabs) await each.minimize();
    check("every window is hidden", (await Promise.all(tabs.map((each) => each.until("document.hidden", 5000).catch(() => false)))).every(Boolean));
    await wait(1500);
    const hidden = Date.now();
    for (let turns = 0; turns < 9; turns += 1) {
      for (const each of tabs) await each.js('document.body.dispatchEvent(new InputEvent("input", { bubbles: true })) && dispatchEvent(new Event("focus"))');
      await wait(5000);
    }
    check("hidden they ask nothing in 45 seconds", statusRequests(hidden).length === 0, statusRequests(hidden).length);
    await tab.restore();
    await tab.until("!document.hidden", 5000);
    await poll("a preparation after the return", () => preheats(hidden).length, 5000).catch(() => {});
    check("shown again it asks at once", preheats(hidden).length === 1, preheats(hidden).length);
    for (const each of tabs.slice(1)) await each.close();
    await lib.clear(tab);
  },

  /** What was prepared counts for one container only. */
  async replaced(tab) {
    const title = "Claude default";
    async function turn(what, wanted) {
      const id = await open(tab, title);
      await waitMode(tab, "Full access", 20000);
      const words = unique(what);
      const count = lib.runs(id).length;
      await write(tab, words);
      const from = Date.now();
      const arrived = lib.arrival(words);
      await tab.enter();
      const at = await arrived;
      const looked = looks(from, "send").map(({ t, fresh, code }) => ({ fresh, code, beforeTheTurn: t * 1000 < at }));
      check(what, JSON.stringify(looked) === JSON.stringify(wanted), looked);
      await expectOutcome(tab, title, id, words, "delivered", { shown: "Full access" });
      await lib.settledRuns(id, count + 1);
    }
    async function prepared() {
      await tab.go("about:blank");
      await wait(6000);
      const from = Date.now();
      await open(tab, title);
      await poll("a finished preparation", () => looks(from, "preheat").some((line) => line.code === 0) || (preheats(from).length > 0 && Date.now() - from > 8000));
    }
    // With a new picker nothing is known but the preparation.
    lib.stopPicker();
    lib.startPicker();
    await prepared();
    replace("sample");
    await turn("replaced after the preparation", [{ fresh: false, code: 0, beforeTheTurn: true }]);
    await turn("the same container again", []);
    await prepared();
    replace("sample");
    await turn("replaced after a send and a preparation", [{ fresh: true, code: 0, beforeTheTurn: true }]);
    lib.stopPicker();
    lib.startPicker();
    await prepared();
    await turn("prepared and not replaced", []);
    // A container that is not this Project's any more.
    await prepared();
    const id = await open(tab, title);
    await waitMode(tab, "Full access", 20000);
    const words = unique("stranger after the preparation");
    await write(tab, words);
    flag("stranger", true);
    await tab.enter();
    await wait(4000);
    await expectOutcome(tab, title, id, words, "kept");
    flag("stranger", false);
    await lib.clear(tab);
  },
};

lib.runParts("candidate", parts, process.argv.slice(2)).catch((error) => { console.error(error); process.exit(1); });
