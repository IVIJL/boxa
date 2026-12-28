// Permission choices: how long they last, and that the CLI gets what the screen shows.
//   modes.cjs compiled|candidate [--attached] PART...    --attached: the page that is already open
const lib = require("./lib.cjs");
const { page, check, wait, open, choose, clear, knownMode, mode, offered, turn, waitMode, write, unique, poll, received, cliOf } = lib;
const [kind, ...rest] = process.argv.slice(2);
const attached = rest[0] === "--attached";
const names = rest.slice(attached ? 1 : 0);

const BOXA = ["Claude in Boxa", "Codex in Boxa"];
const LOWERED = ["Claude lowered", "Codex lowered"];
const HOST = ["Claude on HOST", "Codex on HOST"];
const same = (found, wanted) => JSON.stringify(found) === JSON.stringify(wanted);

async function shows(tab, title, wanted, where) {
  const found = await knownMode(tab, title);
  return check(`${title}: ${wanted} ${where}`, found === wanted, found);
}
async function inNewTab(title, use) {
  const other = await page({ fresh: true });
  await open(other, title);
  await use(other);
  await other.close();
}
async function reload(tab) {
  await tab.reload();
  await wait(1500);
  await tab.until("!!" + lib.EDITOR, 30000);
}

const parts = {
  /** Supervised chosen in a Boxa, in a page beside another one that has the same thread open. */
  async boxa(tab) {
    for (const title of BOXA) {
      const id = await open(tab, title);
      await shows(tab, title, "Full access", "by default");
      const beside = await page({ fresh: true });
      await open(beside, title);
      await shows(beside, title, "Full access", "in a tab that stays open");
      await tab.send("Page.bringToFront");
      await choose(tab, "Supervised");
      await turn(tab, title, id, "Supervised");
      check(`${title}: the tab that stayed open follows`, await waitMode(beside, "Supervised", 5000).catch(() => false), await mode(beside));
      // That tab now writes the whole draft of this thread, with what it knows about its mode.
      await beside.send("Page.bringToFront");
      await write(beside, "typed beside");
      await wait(1500);
      await clear(beside);
      await wait(1500);
      await turn(beside, title, id, "Supervised", "from the tab beside");
      await beside.close();
      await tab.send("Page.bringToFront");
      await reload(tab);
      await shows(tab, title, "Supervised", "after a reload");
      await turn(tab, title, id, "Supervised", "after a reload");
      await inNewTab(title, async (other) => {
        await shows(other, title, "Supervised", "in a new tab");
        await turn(other, title, id, "Supervised", "from a new tab");
      });
      await tab.send("Page.bringToFront");
    }
  },

  /** A higher mode chosen by hand in a Boxa is kept the same way, so nothing is stuck. */
  async raise(tab) {
    const title = "Claude in Boxa";
    const id = await open(tab, title);
    await knownMode(tab, title);
    await choose(tab, "Full access");
    await turn(tab, title, id, "Full access");
    await reload(tab);
    await shows(tab, title, "Full access", "after a reload");
    await choose(tab, "Supervised");
    await wait(1000);
  },

  /** A choice made before the first message, when T3 has only a draft of the thread. */
  async first(tab) {
    await open(tab, "Claude in Boxa");
    await tab.click(lib.button("^New thread in sample"));
    await tab.until('location.pathname.startsWith("/draft/")');
    await wait(1500);
    await shows(tab, "New thread", "Full access", "by default");
    await choose(tab, "Supervised");
    for (const what of ["first message", "second message"]) {
      const words = unique(what);
      await write(tab, words);
      await tab.enter();
      await poll("the turn", () => received(words).length);
      await wait(5000);
      const found = received(words).map((entry) => entry.mode);
      const shown = await mode(tab);
      check(`New thread: ${what} once in Supervised, and Supervised on screen`, same(found, ["default"]) && shown === "Supervised", { found, shown });
    }
  },

  /** What was lowered before still is, on screen, in a new tab and at the CLI. */
  async holds(tab) {
    for (const title of BOXA) {
      const id = await open(tab, title);
      await shows(tab, title, "Supervised", "as chosen before");
      await turn(tab, title, id, "Supervised", "as chosen before");
      await inNewTab(title, (other) => shows(other, title, "Supervised", "in a new tab"));
      await tab.send("Page.bringToFront");
    }
  },
  async lower(tab) {
    for (const title of LOWERED) {
      const id = await open(tab, title);
      await shows(tab, title, "Full access", "by default");
      await choose(tab, "Supervised");
      await turn(tab, title, id, "Supervised", "lowered here");
    }
  },
  async lowered(tab) {
    for (const title of LOWERED) {
      const id = await open(tab, title);
      await shows(tab, title, "Supervised", "as chosen in the other client");
      await turn(tab, title, id, "Supervised", "chosen in the other client");
      await inNewTab(title, (other) => shows(other, title, "Supervised", "in a new tab"));
      await tab.send("Page.bringToFront");
    }
  },
  /** The page that is open while the client or the server changes. */
  async stays(tab) {
    const title = BOXA.find((each) => lib.thread(each).id === new URL(tab.target.url).pathname.split("/").pop());
    await shows(tab, title, "Supervised", "in the page that stayed open");
    await turn(tab, title, lib.thread(title).id, "Supervised", "from the page that stayed open");
  },

  // --- HOST with "auto" in the Lab's settings ---
  async host(tab) {
    for (const title of HOST) {
      const id = await open(tab, title);
      await shows(tab, title, "Auto", "by default");
      check(`${title}: offers Supervised and Auto only`, same(await offered(tab), ["Supervised", "Auto"]), await offered(tab));
      if (cliOf(title) === "claude") {
        await tab.click(lib.PERMISSIONS);
        await wait(500);
        await tab.shot("host-permissions", { x: 530, y: 600, width: 1070, height: 257 });
        await tab.escape();
        await wait(400);
      }
      await turn(tab, title, id, "Auto", "by default");
      await choose(tab, "Supervised");
      await turn(tab, title, id, "Supervised", "lowered");
      await reload(tab);
      await shows(tab, title, "Supervised", "after a reload");
      await inNewTab(title, async (other) => {
        await shows(other, title, "Supervised", "in a new tab");
        await turn(other, title, id, "Supervised", "from a new tab");
      });
      await tab.send("Page.bringToFront");
      await choose(tab, "Auto");
      await turn(tab, title, id, "Auto", "by hand");
      await choose(tab, "Supervised");
      await wait(1000);
    }
  },
  /** Supervised on HOST by hand, whatever an earlier step left there. */
  async hostChosen(tab) {
    for (const title of HOST) {
      await open(tab, title);
      await knownMode(tab, title);
      await choose(tab, "Supervised");
      await wait(1000);
    }
  },
  /** After a switch, in the tab where Supervised was chosen. */
  async hostSwitched(tab) {
    for (const title of HOST) {
      const id = await open(tab, title);
      await shows(tab, title, "Supervised", "in the same tab after a switch");
      await turn(tab, title, id, "Supervised", "after a switch");
      await inNewTab(title, async (other) => {
        // The compiled Lab keeps a lower choice on HOST in its tab. A new one has the configured default.
        await shows(other, title, kind === "compiled" ? "Auto" : "Supervised", "in a new tab after a switch");
      });
      await tab.send("Page.bringToFront");
    }
  },
  /** Both clients in turn: Auto in the draft, then Supervised chosen in the compiled Lab. */
  async hostRaise(tab) {
    for (const title of HOST) {
      await open(tab, title);
      await knownMode(tab, title);
      await choose(tab, "Auto");
      await wait(1000);
    }
  },
  async hostLower(tab) {
    for (const title of HOST) {
      await open(tab, title);
      await shows(tab, title, "Auto", "again, the configured default");
      await choose(tab, "Supervised");
      await wait(1000);
    }
  },

  // --- HOST with "approval-required" in the Lab's settings ---
  async careful(tab) {
    for (const title of HOST) {
      const id = await open(tab, title);
      // A choice made before in either direction, then Auto in place of it, is the hardest case.
      await knownMode(tab, title);
      const beside = await page({ fresh: true });
      await open(beside, title);
      await shows(beside, title, "Supervised", "by default");
      check(`${title}: offers Supervised and Auto only`, same(await offered(beside), ["Supervised", "Auto"]));
      await tab.send("Page.bringToFront");
      await choose(tab, "Auto");
      await turn(tab, title, id, "Auto", "by hand");
      await beside.send("Page.bringToFront");
      await shows(beside, title, "Supervised", "in the tab beside, not raised");
      await turn(beside, title, id, "Supervised", "from the tab beside");
      await beside.close();
      await tab.send("Page.bringToFront");
      await inNewTab(title, (other) => shows(other, title, "Supervised", "in a new tab, not raised"));
      await tab.send("Page.bringToFront");
      await reload(tab);
      await shows(tab, title, "Supervised", "after a reload, Auto by hand was not for good");
      await turn(tab, title, id, "Supervised", "after a reload");
      await choose(tab, "Auto");
      await wait(1000);
    }
  },
  /** The other client, after Auto was chosen by hand. */
  async carefulSwitched(tab) {
    for (const title of HOST) {
      const id = await open(tab, title);
      await shows(tab, title, "Supervised", "in the same tab after a switch, not raised");
      await turn(tab, title, id, "Supervised", "after a switch");
      await inNewTab(title, (other) => shows(other, title, "Supervised", "in a new tab after a switch"));
      await tab.send("Page.bringToFront");
      await choose(tab, "Auto");
      await wait(1000);
    }
  },
};

lib.runParts(kind, parts, names, { attached }).catch((error) => { console.error(error); process.exit(1); });
