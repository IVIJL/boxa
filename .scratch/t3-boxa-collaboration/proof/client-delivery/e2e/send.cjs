// The candidate's two modules in the served page, counted behind the page. send.cjs PART...
const lib = require("./lib.cjs");
const { page, say, check, wait, finish, open, write, attach, draft, received, sleep, isRunning, flag, boundary, since, runs, settledRuns, thread, fs, FAKE, HOME, EDITOR, PREVIEW } = lib;
const same = (found, expected) => JSON.stringify(found) === JSON.stringify(expected);
const image = lib.picture(HOME + "/picture.png");
const NOTICE = 'document.body.innerText.includes("This Project\'s Boxa is asleep")';
const text = (id) => `${id} ${Date.now()}`;
const supervised = { claude: "default", codex: "untrusted/readOnly/user" };
const settled = async (tab, wanted) => { await lib.waitMode(tab, wanted, 20000); await wait(500); };
const clear = async (tab) => {
  await tab.js(EDITOR + ".focus()");
  await tab.key("a", "KeyA", 65, 2);
  await tab.key("Backspace", "Backspace", 8);
};

const parts = {
  /** Claude's own report of 150k tokens, in the row the user sees. */
  async panel(tab) {
    const id = await open(tab, "Claude in Boxa");
    for (const [tokens, tone, shown] of [[149000, "success", "149"], [150000, "warning", "150"], [320000, "error", "320"]]) {
      fs.writeFileSync(FAKE + "usage", String(tokens - 5)); // the stand-in answers with 5 output tokens
      const count = runs(id).length;
      await write(tab, text("panel"));
      await tab.enter();
      await settledRuns(id, count + 1);
      const row = await tab.until(`(() => { const row = [...document.querySelectorAll("aside *, section *, div")].filter((e) => /^Context/.test(e.innerText?.trim() ?? "") && e.innerText.includes("${shown}")).pop(); return row && { text: row.innerText.trim().replaceAll("\\n", " "), html: row.outerHTML }; })()`, 10000).catch(() => null);
      check(`${tokens} tokens`, row?.html.includes(tone), row ? `${row.text} | ${["success", "warning", "error"].filter((name) => row.html.includes(name))}` : "no row");
      if (tokens === 150000) await tab.shot("panel-150k", { x: 1296, y: 0, width: 304, height: 420 });
    }
    fs.rmSync(FAKE + "usage");
  },

  /** A sleeping Boxa: one wake, one native send with the picture, whatever keys are pressed meanwhile. */
  async wake(tab) {
    for (const title of ["Claude asleep", "Codex asleep"]) {
      sleep("second");
      const cli = title.split(" ")[0].toLowerCase();
      const id = await open(tab, title);
      await tab.until(NOTICE, 20000);
      check(`${title}: notice shown, mode ${await lib.mode(tab)}`, true);
      if (cli === "claude") await tab.shot("sleeping-notice", { x: 0, y: 0, width: 1600, height: 857, scale: 0.7 });
      const words = text("wake " + cli);
      const before = boundary(id, words);
      await attach(tab, image);
      await write(tab, words);
      await wait(1500);
      check("writing and attaching wakes nothing", same(since(before, boundary(id, words)), { wakeRequests: 0, starts: 0, turns: 0, messages: 0, received: 0 }));
      flag("hold", true);
      await tab.enter();
      await wait(1500);
      await tab.enter();
      await tab.click(lib.button("^Submit message|^Send"), 3000).catch(() => say("  the send button is not offered while waiting"));
      await wait(1500);
      const held = since(before, boundary(id, words));
      check("held start: one wake, no turn", same(held, { wakeRequests: 1, starts: 1, turns: 0, messages: 0, received: 0 }), held);
      say("  while waiting:", await tab.js('[...document.querySelectorAll("[data-sonner-toast],[role=status],[data-slot*=toast]")].map((e) => (e.innerText ?? "").trim()).filter(Boolean)'));
      if (cli === "claude") await tab.shot("waking", { x: 0, y: 0, width: 1600, height: 857, scale: 0.7 });
      flag("hold", false);
      await settledRuns(id, before.turns + 1, 60000);
      await wait(3000);
      const after = boundary(id, words);
      check("released: one turn", same(since(before, after), { wakeRequests: 1, starts: 1, turns: 1, messages: 1, received: 1 }), since(before, after));
      say("  the wake request:", Object.keys(JSON.parse(after.lastWake)).join(), "| at the CLI:", received(words));
      const [turn] = received(words);
      check("the real turn has Full Access, in the right Boxa, with the picture", /bypassPermissions|dangerFullAccess/.test(turn.mode) && turn.where === "boxa-second" && turn.images === 1);
      const sent = lib.messages(id).find((message) => message.text.includes(words));
      check("the stored message has the picture", sent.attachments.length === 1, sent.attachments.map((file) => [file.type, file.name, file.sizeBytes]));
      check("composer empty again", (await draft(tab)).text === "" && isRunning("second"));
    }
  },

  /** A start that fails: nothing is sent, nothing is lost, only the user sends again. */
  async refuse(tab) {
    for (const title of ["Claude asleep", "Codex asleep"]) {
      sleep("second");
      flag("fail", true);
      const id = await open(tab, title);
      await tab.until(NOTICE, 20000);
      const words = text("refused " + title);
      const before = boundary(id, words);
      await attach(tab, image);
      await write(tab, words);
      await tab.enter();
      await wait(9000);
      const refused = since(before, boundary(id, words));
      check(`${title}: refused start sends nothing`, same(refused, { wakeRequests: 1, starts: 1, turns: 0, messages: 0, received: 0 }), refused);
      const kept = await draft(tab);
      check("text and picture stay in the draft", kept.text.includes(words) && kept.images === 1, kept);
      say("  message:", (await tab.text()).split("\n").filter((line) => /nezda|Akce|Boxa ne|not available/i.test(line)));
      await tab.shot("refused-" + title.split(" ")[0].toLowerCase());
      flag("fail", false);
      await wait(4000);
      check("no send of its own afterwards", boundary(id, words).turns === before.turns);
      await tab.js(EDITOR + ".focus()");
      await tab.enter();
      await settledRuns(id, before.turns + 1, 60000);
      await wait(2000);
      const retried = since(before, boundary(id, words));
      check("one explicit retry sends once", same(retried, { wakeRequests: 2, starts: 2, turns: 1, messages: 1, received: 1 }), retried);
      check("with the picture", lib.messages(id).find((message) => message.text.includes(words)).attachments.length === 1, received(words));
    }
  },

  /** The page is reloaded while a Boxa starts. */
  async leave(tab) {
    sleep("second");
    const id = await open(tab, "Claude asleep");
    await tab.until(NOTICE + ' || document.body.innerText.includes("Boxa spí")', 20000);
    const words = text("left");
    const before = boundary(id, words);
    await attach(tab, image);
    await write(tab, words);
    await wait(1500);
    const kept = await draft(tab);
    flag("hold", true);
    await tab.enter();
    await wait(1500);
    const waiting = await draft(tab);
    await tab.reload();
    await wait(1500);
    flag("hold", false);
    await tab.until("!!" + EDITOR, 20000);
    await wait(6000);
    const found = await draft(tab);
    const did = since(before, boundary(id, words));
    check("a reload during the wait sends nothing", did.turns === 0 && did.received === 0, did);
    check("draft and picture are there after the reload", found.text.includes(words) && found.images === kept.images, { kept, waiting, found });
    await tab.shot("left");
    await clear(tab);
    for (let left = await tab.js(PREVIEW); left > 0; left -= 1) await tab.click('[...document.querySelectorAll("button")].find((e) => /^Remove/.test(e.getAttribute("aria-label") || ""))').catch(() => {});
  },

  /** HOST offers Supervised and Auto, and the turn runs in the mode on screen. */
  async host(tab) {
    for (const title of ["Claude on HOST", "Codex on HOST"]) {
      const cli = title.split(" ")[0].toLowerCase();
      const id = await open(tab, title);
      await settled(tab, "Auto");
      const offered = await lib.offered(tab);
      check(`${title}: offers Supervised and Auto only`, same(offered, ["Supervised", "Auto"]), offered);
      if (cli === "claude") {
        await tab.click(lib.PERMISSIONS);
        await wait(500);
        await tab.shot("host-picker", { x: 530, y: 600, width: 1070, height: 257 });
        await tab.escape();
        await wait(400);
      }
      for (const wanted of ["Auto", "Supervised", "Auto"]) {
        if ((await lib.mode(tab)) !== wanted) await lib.choose(tab, wanted);
        const words = text(`host ${cli} ${wanted}`);
        const before = boundary(id, words);
        await write(tab, words);
        await tab.enter();
        await settledRuns(id, before.turns + 1);
        const did = since(before, boundary(id, words));
        const [turn] = received(words);
        const low = turn?.mode === supervised[cli];
        check(`sent in ${wanted}: one turn, no wake`, same(did, { wakeRequests: 0, starts: 0, turns: 1, messages: 1, received: 1 }) && low === (wanted === "Supervised") && !/bypass|dangerFull/.test(turn.mode), JSON.stringify([turn, thread(title).mode]));
        check("the choice stays on screen after the turn", (await lib.mode(tab)) === wanted, await lib.mode(tab));
      }
    }
  },

  /** Permissions lowered while the check is still running: the higher mode must never go out. */
  async downgrade(tab) {
    for (const title of ["Claude asleep", "Codex asleep", "Claude on HOST", "Codex on HOST"]) {
      const host = title.endsWith("HOST");
      const cli = title.split(" ")[0].toLowerCase();
      if (!host) sleep("second");
      const id = await open(tab, title);
      await settled(tab, host ? "Auto" : "Full access").catch(async () => say("  mode", await lib.mode(tab)));
      if (!host) await tab.until(NOTICE, 20000);
      const words = text("lowered " + title);
      const before = boundary(id, words);
      await attach(tab, image);
      await write(tab, words);
      flag(host ? "hold-ps" : "hold", true);
      await tab.enter();
      await wait(1000);
      await lib.choose(tab, "Supervised");
      const held = since(before, boundary(id, words));
      flag(host ? "hold-ps" : "hold", false);
      await wait(12000);
      const after = since(before, boundary(id, words));
      check(`${title}: lowered during the wait, no turn at all`, held.turns === 0 && after.turns === 0 && after.received === 0, after);
      const kept = await draft(tab);
      check("draft and picture kept, Supervised on screen", kept.text.includes(words) && kept.images === 1 && (await lib.mode(tab)) === "Supervised");
      say("  message:", (await tab.text()).split("\n").filter((line) => /changed while|not sent/i.test(line)));
      await tab.js(EDITOR + ".focus()");
      await tab.enter();
      await settledRuns(id, before.turns + 1, 60000);
      const [turn, ...more] = received(words);
      check("sent again by the user, once, in Supervised", more.length === 0 && turn.mode === supervised[cli], turn);
      await lib.choose(tab, host ? "Auto" : "Full access");
    }
  },
};

(async () => {
  const tab = await page();
  await tab.send("Page.bringToFront");
  await lib.signIn(tab);
  check("candidate served", (await lib.client(tab)) === "candidate");
  for (const part of process.argv.slice(2)) {
    say("## " + part);
    try {
      await parts[part](tab);
    } catch (error) {
      check(part, false, error.message);
      await tab.shot("error-" + part);
    }
    for (const name of ["hold", "hold-ps", "fail"]) flag(name, false);
  }
  say("problems in the browser:", JSON.stringify(tab.logs.filter((line) => !line.includes("favicon"))));
  await finish();
})().catch((error) => { console.error(error); process.exit(1); });
