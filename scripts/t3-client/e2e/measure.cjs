// Times of the first, a repeated and a waking send in one variant. measure.cjs compiled|without|with
// Every first send meets a new picker, which has checked nothing yet, and a new thread, whose CLI has to start.
const lib = require("./lib.cjs");
const { say, check, wait, poll, unique, runs, settledRuns, atPicker, sleep, waitMode, NOTICE, EDITOR, MODE, OUT, T3, fs } = lib;
const variant = process.argv[2];
const REPEATS = 2;

/** Notes in the page when Enter was pressed and when the screen first showed what became of it. */
const watch = (words) => `(() => {
  const words = ${JSON.stringify(words)}, seen = globalThis.measured = {};
  const now = () => performance.timeOrigin + performance.now();
  const look = () => {
    const page = document.body.textContent, inEditor = ${EDITOR}?.textContent.includes(words);
    if (!inEditor) seen.emptied ??= now();
    if (page.split(words).length > (inEditor ? 2 : 1)) seen.shown ??= now();
    if (/Starting this Project's Boxa|Připravuji Boxu a ověřuji/.test(page)) seen.notice ??= now();
    if (!seen.emptied || !seen.shown) requestAnimationFrame(look);
  };
  addEventListener("keydown", (event) => {
    seen.enter = performance.timeOrigin + event.timeStamp;
    requestAnimationFrame(look);
  }, { capture: true, once: true });
})()`;

async function send(tab, id, what, extra = {}) {
  const words = unique(what);
  const count = runs(id).length;
  await tab.js(EDITOR + ".focus()");
  await tab.type(words);
  await tab.until(`${EDITOR}.innerText.includes(${JSON.stringify(words)})`);
  await tab.js(watch(words));
  const from = Date.now();
  const arrived = lib.arrival(words);
  await tab.enter();
  const at = await arrived;
  const seen = await tab.until("measured.emptied && measured.shown && measured");
  await settledRuns(id, count + 1);
  const all = atPicker(from);
  const asked = all.find((line) => line.path === "/wake" && line.body);
  const answered = all.find((line) => line.path === "/wake" && line.status);
  const since = (time) => Math.round(time - seen.enter);
  const row = {
    variant, what,
    wake: Math.round((answered.t - asked.t) * 1000),
    // A notice about the start, or the message in the conversation, whichever came first.
    visible: since(Math.min(seen.shown, seen.emptied, seen.notice ?? Infinity)),
    shown: since(seen.shown), cli: since(at),
    toPicker: since(asked.t * 1000), afterPicker: Math.round(at - answered.t * 1000),
    looked: all.filter((line) => line.ready === "send" && "code" in line).length, ...extra,
  };
  check(`${variant}, ${what}`, answered.status === 200 && lib.received(words).length === 1, row);
  fs.appendFileSync(OUT + "times.jsonl", JSON.stringify(row) + "\n");
  await wait(3000);
}

/** A page that is not open yet, a picker that knows nothing and a thread without a CLI. */
async function begin(tab, like, title) {
  await tab.go("about:blank");
  lib.stopPicker();
  lib.startPicker();
  const id = await lib.createThread(title, like);
  await wait(6000);
  return { id, load: async (ready) => {
    const started = Date.now();
    await tab.go(`${T3}/${lib.environment()}/${id}`);
    await tab.until(`!!${EDITOR} && ${ready}`, 30000);
    return Date.now() - started;
  } };
}
const KNOWN = `${MODE} === "Full access"`; // The picker's first answer is there.

lib.runParts(variant === "compiled" ? "compiled" : "candidate", {
  async times(tab) {
    sleep("sample", false);
    for (const [what, pause] of [["first send at once", 0], ["first send after 8 s", 8000], ["first send at once", 0], ["first send after 8 s", 8000]]) {
      const { id, load } = await begin(tab, "Claude in Boxa", unique(what));
      const loaded = await load(KNOWN);
      await wait(pause);
      await send(tab, id, what, { loaded });
      if (pause) for (let turns = 0; turns < REPEATS; turns += 1) await send(tab, id, "repeated send");
    }
    for (let turns = 0; turns < 2; turns += 1) {
      sleep("second");
      const { id, load } = await begin(tab, "Claude asleep", unique("waking"));
      await load(`${NOTICE} || document.body.innerText.includes("Boxa spí")`);
      await tab.until(KNOWN);
      await wait(8000);
      await send(tab, id, "send that wakes a Boxa");
    }
  },
}, ["times"]).catch((error) => { console.error(error); process.exit(1); });
