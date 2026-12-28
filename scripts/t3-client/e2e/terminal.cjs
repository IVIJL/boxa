// The terminal of a Boxa: the drawer, the run arrow of a shell block and the shortcut for WezTerm. The shell
// is real, reached through the Lab's launcher, and writes down where it runs. Only its Boxa is a stand-in.
const lib = require("./lib.cjs");
const { check, wait, open, turn, knownMode, poll, sleep, isRunning, flag, atPicker, lines, draft, runs, turnsAtCli, thread, environment, button, withRpc, HOME, FAKE, fs } = lib;
const TITLE = "Claude asleep";
const TOGGLE = button("^Toggle terminal drawer");
const NOTICE = 'document.querySelector("[data-boxa-terminal]")';
/** T3 focuses the empty drawer first, which ignores letters until the terminal has loaded. */
const FOCUSED = 'document.activeElement?.matches("[data-terminal-owner=drawer] :is(textarea, input)") === true';
const BANNER = 'document.body.innerText.includes("Boxa spí")';
const REFUSED = "Boxa zůstala vypnutá, terminál se neotevřel.";
const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
const read = (name) => (fs.existsSync(FAKE + name) ? fs.readFileSync(FAKE + name, "utf8").trim().split("\n") : []);
const drawer = (tab) => tab.key("j", "KeyJ", 74, 2);
const starts = () => lines(FAKE + "launcher.log").filter((entry) => entry[1] === "start").map((entry) => entry[2]);
const asked = (from) => atPicker(from).filter((line) => line.path === "/control" && line.body).map(({ body }) => JSON.parse(body));

/** Types with real keys, wherever they go. */
async function keys(tab, text) {
  for (const letter of text) await tab.key(letter, letter === " " ? "Space" : "Key" + letter.toUpperCase(), letter.toUpperCase().charCodeAt(0), 0, letter);
  await tab.enter();
}
/** A command typed now must reach neither the composer nor an agent. */
async function typedNowhere(tab, id, when) {
  const before = { runs: runs(id).length, atCli: turnsAtCli().length };
  await keys(tab, "touch leaked");
  await wait(1500);
  const after = { runs: runs(id).length, atCli: turnsAtCli().length };
  const { text } = await draft(tab);
  check(`a command typed after ${when} reaches neither the composer nor an agent`, text === "" && same(before, after), { text, before, after });
}
const asleep = async (tab) => {
  sleep("second");
  await tab.until(BANNER, 20000);
};
const shells = (from) => lines(FAKE + "docker.log").filter(([at, args]) => at * 1000 >= from && args.at(-1) === "zsh").length;
const steps = (from) => asked(from).map(({ step }) => step);

lib.runParts("candidate", {
  async refused(tab) {
    const id = await open(tab, TITLE);
    await asleep(tab);
    const [from, count] = [Date.now(), starts().length];
    tab.answer(false);
    await drawer(tab);
    await tab.until(`${NOTICE}?.innerText.includes(${JSON.stringify(REFUSED)})`);
    check("the user was asked for the right Boxa", tab.logs.some((line) => line === "dialog Spustit Boxu „second“ pro terminál?"), tab.logs);
    await typedNowhere(tab, id, "a refusal");
    check("a refusal starts nothing", starts().length === count && !isRunning("second") && same(steps(from), ["check"]), steps(from));
    await tab.shot("terminal-refused");
    await tab.escape();
    await tab.until("!" + NOTICE);
  },

  async failed(tab) {
    const id = await open(tab, TITLE);
    await asleep(tab);
    const count = starts().length;
    tab.answer(true);
    flag("fail", true);
    await tab.click(TOGGLE);
    await tab.until("!!" + NOTICE + '?.querySelector("[role=alert]")', 60000);
    const reason = await tab.js(NOTICE + ".innerText");
    await typedNowhere(tab, id, "a failed start");
    check("a failed start gives a reason and opens nothing", starts().length === count + 1 && !isRunning("second") && !(await tab.js(FOCUSED)), reason);
    flag("fail", false);
  },

  /** The user goes to another thread while the Boxa starts. */
  async moved(tab) {
    await open(tab, TITLE);
    await asleep(tab);
    await tab.js("window.samePage = true; 0");
    const [from, count] = [Date.now(), starts().length];
    tab.answer(true);
    flag("hold", true);
    try {
      await drawer(tab);
      await poll("the start", () => starts().length === count + 1);
      await tab.click('[...document.querySelectorAll("[data-sidebar=content] *")].find((e) => e.children.length === 0 && e.innerText?.trim() === "Claude default")');
      await tab.until(`location.pathname.endsWith("${thread("Claude default").id}") && !!${lib.EDITOR}`);
    } finally {
      flag("hold", false);
    }
    await poll("the running Boxa", () => isRunning("second"));
    await wait(4000);
    check("a thread changed while waiting gets no terminal, in neither of the two", shells(from) === 0 && !(await tab.js(`${FOCUSED} || !!${NOTICE}`)) && (await tab.js("window.samePage === true")), { shells: shells(from), steps: steps(from) });
    sleep("second");
  },

  async drawer(tab) {
    const id = await open(tab, TITLE);
    await tab.until(BANNER, 20000);
    await tab.js("window.samePage = true; 0");
    const [from, count] = [Date.now(), starts().length];
    await tab.click(TOGGLE);
    await tab.until(FOCUSED, 60000);
    await keys(tab, "echo $0 $BOX $PWD >>" + FAKE + "where");
    const where = await poll("the shell's answer", () => read("where").length && read("where"));
    check("zsh in the right Boxa and directory", same(where, [`zsh boxa-second ${HOME}/Projekty/second`]), where);
    check("the Boxa was started once", same(starts().slice(count), [HOME + "/Projekty/second"]) && same(steps(from), ["check", "start"]), steps(from));
    const target = { action: "terminal", environment: environment(), project: thread(TITLE).project, thread: id, external: false };
    check("for the right thread and Project", asked(from).every(({ step: _, ...rest }) => same(rest, target)), asked(from));

    await tab.until('!document.body.innerText.includes("Boxa spí") && !document.body.innerText.includes("Připravuji Boxu")', 40000);
    const providers = await withRpc((rpc) => rpc("server.getConfig", {})).then((config) => config.providers.filter(({ instanceId }) => instanceId.endsWith(JSON.parse(thread(TITLE).payload).modelSelection.instanceId.split("-p")[1])));
    check("both providers of the Boxa are available", providers.length === 2 && providers.every(({ status }) => status === "ready"), providers.map(({ instanceId, status }) => [instanceId.split("-")[0], status]));
    await tab.shot("terminal-open");
    await drawer(tab);
    await tab.until(`!(${FOCUSED})`);
    await turn(tab, TITLE, id, await knownMode(tab, TITLE), "CODEBLOCK after a terminal");
    check("all of that without a reload", await tab.js("window.samePage === true"));
  },

  /** After drawer, so the Boxa runs. This thread has no shell yet. */
  async running(tab) {
    await open(tab, "Codex asleep");
    const [from, count, logs] = [Date.now(), starts().length, tab.logs.length];
    check("the Boxa runs already", isRunning("second"));
    await drawer(tab);
    await tab.until(FOCUSED, 60000);
    await keys(tab, "echo $0 $BOX $PWD >>" + FAKE + "running");
    const where = await poll("the shell's answer", () => read("running").length && read("running"));
    check("in a running Boxa the drawer opens zsh there, without a question or a start", same(where, [`zsh boxa-second ${HOME}/Projekty/second`]) && starts().length === count && same(steps(from), ["check"]) && !tab.logs.slice(logs).some((line) => line.startsWith("dialog")), { where, steps: steps(from) });
  },

  async arrow(tab) {
    await open(tab, TITLE);
    const arrow = button("^Run in terminal");
    await tab.until("!!" + arrow);
    await asleep(tab);
    // A profile that takes its time, in this Boxa only.
    fs.writeFileSync("/home/node/.bashrc", "sleep 2\n");
    const count = starts().length;
    tab.answer(false);
    await tab.click(arrow);
    await tab.until(`${NOTICE}?.innerText.includes(${JSON.stringify(REFUSED)})`);
    await tab.escape();
    await wait(1000);
    check("the run arrow runs and starts nothing after a refusal", read("chat.txt").length === 0 && starts().length === count);
    tab.answer(true);
    await tab.click(arrow);
    await tab.click(arrow).catch(() => {});
    await poll("the command", () => read("chat.txt").length, 60000);
    await wait(3000);
    check("after consent, a slow shell and a double click the command ran once, in the right Boxa", same(read("chat.txt"), ["chat-boxa-second"]) && starts().length === count + 1, [read("chat.txt"), starts().length - count]);
    fs.rmSync("/home/node/.bashrc");
  },

  async wezterm(tab) {
    const id = await open(tab, "Claude in Boxa");
    const from = Date.now();
    await tab.key("j", "KeyJ", 74, 1 + 2);
    await tab.until(NOTICE + '?.innerText.includes("WezTerm se ve Windows nepodařilo najít.")');
    await typedNowhere(tab, id, "a missing WezTerm");
    const wanted = { action: "terminal", environment: environment(), project: thread("Claude in Boxa").project, thread: id, external: true, step: "check" };
    check("Ctrl+Alt+J: one request, for the visible thread", same(asked(from), [wanted]), asked(from));
  },
}, process.argv.slice(2)).catch((error) => { console.error(error); process.exit(1); });
