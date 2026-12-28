// Ways to start the agent that go around the composer's own check: the queue, Resume, /compact and a side
// chat. The server keeps the higher mode of the first turn, so each case shows whether the lower one on
// screen counts. The commands themselves are in modules/send/commands.browser.test.ts.
const lib = require("./lib.cjs");
const { check, wait, open, write, choose, permissions, dismiss, knownMode, mode, waitMode, poll, unique, flag, cliOf, runs, turnsAtCli, received, button, sleep, isRunning, AT_CLI, ITEMS, NAME } = lib;
const FULL = "Full access";
const active = (id) => runs(id).some((run) => /running|starting|preparing/.test(run.status));

/** A new thread that shows Full access. */
async function begin(tab, name, like) {
  if (like.endsWith("asleep")) sleep("second", false);
  const title = like.replace(" ", ` ${unique(name)} `); // a repeated run must not meet the old thread
  await lib.createThread(title, like);
  const id = await open(tab, title);
  await knownMode(tab, title);
  await waitMode(tab, FULL, 5000);
  return id;
}
async function send(tab, words) {
  await write(tab, words);
  await tab.enter();
  await poll(words + " at the CLI", () => received(words).length);
}
/** A turn that runs until `flag("hold-turn", false)`, and a message that waits behind it. */
async function queueBehindTurn(tab, id, like, words) {
  flag("hold-turn", true);
  await send(tab, unique("HOLDTURN " + cliOf(like)));
  await tab.until("!!" + button("^Stop generation"));
  await write(tab, words);
  await tab.key("Enter", "Enter", 13, 2, "\r"); // Ctrl+Enter. Enter alone goes into the turn
  await poll("a queued message", () => runs(id).some((run) => run.status === "queued"));
  await tab.until("!!" + button("^Edit queued message"));
}
async function stop(tab, id) {
  await tab.click(button("^Stop generation"));
  await poll("the stopped turn", () => !active(id));
  await tab.until("!!" + button("^Resume thread"));
  flag("hold-turn", false);
  await wait(2000); // T3 takes no Resume while it still settles the stopped turn
}
/** Exactly these turns reach a CLI after `act`, all in one Boxa and one mode. */
async function expectTurns(what, act, texts, { where = "boxa-sample", as }) {
  const before = new Set(turnsAtCli().map(({ key }) => key));
  const fresh = () => turnsAtCli().filter(({ key }) => !before.has(key));
  await act();
  await poll(what, () => fresh().length >= texts.length, 60000).catch(() => {});
  await wait(2500); // a second delivery would come within this time
  const turns = fresh();
  const right = turns.length === texts.length && turns.every((turn, at) => turn.text.includes(texts[at]) && turn.where === where && AT_CLI[turn.cli][as].test(turn.mode));
  check(`${what}: ${texts.length} in ${as}`, right, turns.map(({ where: at, mode: got, text }) => [at, got, text.slice(0, 80)]));
}

lib.runParts("candidate", {
  async normal(tab) {
    await begin(tab, "normal", "Claude in Boxa");
    const words = unique("normal");
    await expectTurns("a normal send", () => send(tab, words), [words], { as: await mode(tab) });
  },
  // Codex can change its mode for the next turn. Claude cannot, so its mode on screen has to stay too.
  async queue(tab) {
    for (const [like, shown] of [["Codex in Boxa", "Supervised"], ["Claude in Boxa", FULL]]) {
      const id = await begin(tab, "queue", like);
      const words = unique("queued");
      await queueBehindTurn(tab, id, like, words);
      await permissions(tab);
      await tab.click(ITEMS + `.find((e) => ${NAME}(e) === "Supervised")`);
      const refused = 'document.body.innerText.includes("The permissions stay as they were")';
      if (shown === FULL) await tab.until(refused);
      else await waitMode(tab, shown, 5000);
      await dismiss(tab);
      check(`${like}: ${shown} on screen, ${shown === FULL ? "with" : "without"} a notice`, (await mode(tab)) === shown && (await tab.js(refused)) === (shown === FULL));
      await expectTurns(`${like}, lowered while queued`, () => flag("hold-turn", false), [words], { as: shown });
    }
  },
  async resume(tab) {
    const id = await begin(tab, "resume", "Claude in Boxa");
    const words = unique("resumed");
    await queueBehindTurn(tab, id, "Claude in Boxa", words);
    await stop(tab, id);
    await choose(tab, "Supervised");
    await expectTurns("Resume and the queue", () => tab.click(button("^Resume thread")), ["", words], { as: "Supervised" });
  },
  async asleep(tab) {
    const id = await begin(tab, "asleep", "Codex asleep");
    const words = unique("resumed asleep");
    await queueBehindTurn(tab, id, "Codex asleep", words);
    await stop(tab, id);
    sleep("second");
    await tab.until(lib.NOTICE, 20000);
    await expectTurns("Resume and the queue in a sleeping Boxa", () => tab.click(button("^Resume thread")), ["", words], { as: FULL, where: "boxa-second" });
    check("the Boxa was started", isRunning("second"));
  },
  async compact(tab) {
    const id = await begin(tab, "compact", "Claude in Boxa");
    await send(tab, unique("first"));
    await poll("the end of the first turn", () => !active(id));
    await choose(tab, "Supervised");
    await expectTurns("/compact", async () => {
      await write(tab, "/compact");
      await wait(600);
      await tab.enter();
      await wait(600);
      if ((await lib.draft(tab)).text) await tab.enter(); // the first one took it from the menu
    }, ["/compact"], { as: "Supervised" });
  },
  // The next message is written in the side chat itself, which has a composer of its own.
  async side(tab) {
    const id = await begin(tab, "side", "Claude in Boxa");
    await send(tab, unique("first"));
    await poll("the end of the first turn", () => !active(id));
    await choose(tab, "Supervised");
    const words = unique("aside");
    await expectTurns("a side chat", async () => {
      await write(tab, "/side " + words);
      await wait(400);
      await tab.enter();
    }, [words], { as: "Supervised" });
    const editors = '[...document.querySelectorAll("[contenteditable=true]")]';
    await tab.until(editors + ".length > 1");
    const next = unique("next aside");
    const higher = await tab.js(`[...${editors}.pop().closest("form").querySelectorAll("button")].some((e) => /^Permissions/.test(e.getAttribute("aria-label") || ""))`);
    check("the side chat shows Supervised", !higher);
    await expectTurns("the next message in it", async () => {
      await tab.js(editors + ".pop().focus()");
      await tab.type(next);
      await wait(400);
      await tab.enter();
    }, [next], { as: "Supervised" });
  },
}, ["normal", "queue", "resume", "asleep", "compact", "side"]).catch((error) => { console.error(error); process.exit(1); });
