// Sends that wait, fail or are overtaken, each with a picture. Every one must end as lib.outcome says.
//   send.cjs PART...
const lib = require("./lib.cjs");
const { say, check, wait, open, write, attach, choose, knownMode, mode, waitMode, expectOutcome, pressEnter, clear, sleep, isRunning, flag, boundary, since, runs, settledRuns, unique, cliOf, NOTICE, FAKE, LAUNCHER, execFileSync, fs } = lib;
const image = lib.picture(lib.HOME + "/picture.png");
const same = (found, wanted) => JSON.stringify(found) === JSON.stringify(wanted);
const NOTHING = { wakeRequests: 0, starts: 0, turns: 0, messages: 0, received: 0 };
const ASLEEP = ["Claude asleep", "Codex asleep"];
const HOST = ["Claude on HOST", "Codex on HOST"];

/** Opens a thread in `wanted` and leaves a message with a picture in the draft, unsent. */
async function prepare(tab, title, what, wanted) {
  if (title.endsWith("asleep")) sleep("second");
  const id = await open(tab, title);
  if (title.endsWith("asleep")) await tab.until(NOTICE, 20000);
  if ((await knownMode(tab, title)) !== wanted) {
    await choose(tab, wanted);
    // Auto by hand on HOST goes out without asking the picker. After a reload it is the default again, which asks.
    if (title.endsWith("HOST")) {
      await wait(1000);
      await tab.reload();
      await wait(1500);
      await waitMode(tab, wanted, 30000);
    }
  }
  const words = unique(`${what} ${cliOf(title)}`);
  const before = boundary(id, words);
  await attach(tab, image);
  await write(tab, words);
  await wait(1200);
  return { id, words, before, did: () => since(before, boundary(id, words)) };
}
/** The user presses Enter once more, in the mode on screen. */
async function again(tab, title, { id, words, before }, shown) {
  await waitMode(tab, shown, 20000);
  await pressEnter(tab);
  await expectOutcome(tab, title, id, words, "delivered", { images: 1, shown });
  await settledRuns(id, before.turns + 1, 60000);
  check(`${title}: one turn in all`, runs(id).length === before.turns + 1);
}
const messageLines = async (tab) => (await tab.text()).split("\n").filter((line) => /změnil|neodešla|nebyla odesl|nezda|nemá|není|nejde|neodpov/i.test(line)).slice(0, 4);

const parts = {
  /** A sleeping Boxa: one start and one turn with the picture, whatever keys are pressed meanwhile. */
  async wake(tab) {
    for (const title of ASLEEP) {
      const sending = await prepare(tab, title, "wake", "Full access");
      if (title === ASLEEP[0]) await tab.shot("sleeping-notice", { x: 0, y: 0, width: 1600, height: 857, scale: 0.7 });
      check(`${title}: writing and attaching wakes nothing`, same(sending.did(), NOTHING), sending.did());
      flag("hold", true);
      for (let presses = 0; presses < 3; presses += 1) {
        await pressEnter(tab);
        await wait(700);
      }
      await tab.click(lib.button("^Submit message|^Send"), 2000).catch(() => say("  the send button is not offered while waiting"));
      await wait(1000);
      check(`${title}: one start, nothing sent while it lasts`, same(sending.did(), { ...NOTHING, wakeRequests: 1, starts: 1 }), sending.did());
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      flag("hold", false);
      await expectOutcome(tab, title, sending.id, sending.words, "delivered", { images: 1, shown: "Full access" });
      await settledRuns(sending.id, sending.before.turns + 1, 60000);
      check(`${title}: one start, one turn`, same(sending.did(), { wakeRequests: 1, starts: 1, turns: 1, messages: 1, received: 1 }), sending.did());
      check(`${title}: in its own Boxa, which runs now`, lib.received(sending.words)[0]?.where === "boxa-second" && isRunning("second"));
    }
  },

  /** The Boxa does not start. */
  async failed(tab) {
    for (const title of ASLEEP) {
      const sending = await prepare(tab, title, "failed start", "Full access");
      flag("fail", true);
      await pressEnter(tab);
      await wait(6000);
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      check(`${title}: it was tried once`, same(sending.did(), { ...NOTHING, wakeRequests: 1, starts: 1 }), sending.did());
      say("  message:", await messageLines(tab));
      flag("fail", false);
      await again(tab, title, sending, "Full access");
    }
  },

  /** The picker refuses, because the Boxa now says it belongs to another Project. */
  async refused(tab) {
    const title = "Claude default";
    const sending = await prepare(tab, title, "refused", "Full access");
    flag("stranger", true);
    await pressEnter(tab);
    await wait(6000);
    await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
    check(`${title}: the picker was asked and refused`, sending.did().wakeRequests === 1 && lib.lines(FAKE + "picker.jsonl").filter((line) => line.path === "/wake" && line.status).at(-1).status >= 400, sending.did());
    say("  message:", await messageLines(tab));
    flag("stranger", false);
    await again(tab, title, sending, "Full access");
  },

  /** The page is loaded again while a Boxa starts. */
  async leave(tab) {
    const title = ASLEEP[0];
    const sending = await prepare(tab, title, "left", "Full access");
    flag("hold", true);
    await pressEnter(tab);
    await wait(1500);
    await tab.reload();
    await wait(1500);
    flag("hold", false);
    await tab.until("!!" + lib.EDITOR, 20000);
    await wait(6000);
    await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
    await again(tab, title, sending, "Full access");
  },

  /** Permissions lowered while the picker is asked. */
  async lowered(tab) {
    for (const title of [...ASLEEP, ...HOST]) {
      const host = title.endsWith("HOST");
      const highest = host ? "Auto" : "Full access";
      const sending = await prepare(tab, title, "lowered", highest);
      const gate = host ? "hold-ps" : "hold";
      flag(gate, true);
      await pressEnter(tab);
      await wait(1000);
      await choose(tab, "Supervised");
      check(`${title}: lowered before anything left`, sending.did().received === 0 && sending.did().turns === 0);
      flag(gate, false);
      await wait(8000);
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      check(`${title}: Supervised on screen`, (await mode(tab)) === "Supervised", await mode(tab));
      say("  message:", await messageLines(tab));
      await again(tab, title, sending, "Supervised");
      await choose(tab, highest);
      await wait(800);
    }
  },

  /** Permissions lowered after T3 emptied the composer, while it still uploads the picture. */
  async upload(tab) {
    for (const title of ["Claude default", "Codex lowered", ...HOST]) {
      const highest = title.endsWith("HOST") ? "Auto" : "Full access";
      const paused = [];
      const held = tab.on("Fetch.requestPaused", ({ requestId, request }) => {
        if (request.method === "OPTIONS") return void tab.send("Fetch.continueRequest", { requestId });
        paused.push(requestId);
      });
      await tab.send("Fetch.enable", { patterns: [{ urlPattern: "*attachments*" }] });
      const sending = await prepare(tab, title, "during upload", highest);
      await pressEnter(tab);
      const waited = await tab.until(`${lib.EDITOR}.innerText.trim() === ""`, 15000).catch(() => false);
      check(`${title}: T3 emptied the composer and waits for the upload`, waited && paused.length > 0 && sending.did().messages === 0, { waited, paused: paused.length, ...sending.did() });
      await choose(tab, "Supervised");
      held();
      for (const requestId of paused) await tab.send("Fetch.continueRequest", { requestId });
      await tab.send("Fetch.disable");
      await wait(4000);
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      check(`${title}: Supervised on screen`, (await mode(tab)) === "Supervised", await mode(tab));
      say("  message:", await messageLines(tab));
      await again(tab, title, sending, "Supervised");
      await choose(tab, highest);
      await wait(800);
    }
  },

  /** The picker dies while the page is open, then comes back. */
  async outage(tab) {
    for (const title of ["Claude default", "Codex lowered", ...HOST]) {
      const highest = title.endsWith("HOST") ? "Auto" : "Full access";
      const sending = await prepare(tab, title, "no picker", highest);
      lib.stopPicker();
      await pressEnter(tab); // the page still shows the higher mode
      await wait(6000);
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      say("  message:", await messageLines(tab));
      check(`${title}: falls to Supervised without the picker`, await waitMode(tab, "Supervised", 25000).catch(() => false), await mode(tab));
      if (title.endsWith("HOST")) await again(tab, title, sending, "Supervised"); // needs no picker
      lib.startPicker();
      check(`${title}: ${highest} again with the picker`, (await waitMode(tab, highest, 40000).catch(() => false)) === true, await mode(tab));
      if (!title.endsWith("HOST")) await again(tab, title, sending, highest);
    }
  },

  /** The whole Lab is down while the user sends, then starts again. */
  async restart(tab) {
    for (const title of ["Claude default", "Codex on HOST"]) {
      const highest = title.endsWith("HOST") ? "Auto" : "Full access";
      const sending = await prepare(tab, title, "Lab down", highest);
      execFileSync("python3", ["-IB", LAUNCHER, "--stop"]);
      await wait(1500);
      await pressEnter(tab);
      await wait(6000);
      execFileSync("python3", ["-IB", LAUNCHER, "--json"], { stdio: "ignore" });
      await wait(20000);
      await expectOutcome(tab, title, sending.id, sending.words, "kept", { images: 1 });
      await again(tab, title, sending, highest);
    }
  },

  /** Claude's own report of its tokens, in the row the user sees. */
  async panel(tab) {
    const id = await open(tab, "Claude default");
    for (const [tokens, tone, shown] of [[149000, "success", "149"], [150000, "warning", "150"], [320000, "error", "320"]]) {
      fs.writeFileSync(FAKE + "usage", String(tokens - 5)); // the stand-in answers with 5 output tokens
      const count = runs(id).length;
      await write(tab, unique("panel"));
      await tab.enter();
      await settledRuns(id, count + 1);
      const row = await tab.until(`(() => { const row = [...document.querySelectorAll("aside *, section *, div")].filter((e) => /^Context/.test(e.innerText?.trim() ?? "") && e.innerText.includes("${shown}")).pop(); return row && { text: row.innerText.trim().replaceAll("\\n", " "), html: row.outerHTML }; })()`, 10000).catch(() => null);
      const tones = row && ["success", "warning", "error"].filter((name) => row.html.includes(name));
      check(`${tokens} tokens are ${tone}`, same(tones, [tone]), row ? `${row.text} | ${tones}` : "no row");
      if (tokens === 150000) await tab.shot("panel-150k", { x: 1296, y: 0, width: 304, height: 420 });
    }
    fs.rmSync(FAKE + "usage");
  },
};

lib.runParts("candidate", Object.fromEntries(Object.entries(parts).map(([name, part]) => [name, async (tab) => {
  try { await part(tab); } finally {
    await tab.send("Fetch.disable").catch(() => {});
    await clear(tab).catch(() => {});
  }
}])), process.argv.slice(2)).catch((error) => { console.error(error); process.exit(1); });
