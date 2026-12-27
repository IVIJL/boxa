// Two tabs that stay open while the client is switched under them.
//   stale.cjs before KIND            opens them in the old client and leaves the browser running
//   stale.cjs after OLD NEW          looks at them once the other client is served
const lib = require("./lib.cjs");
const { page, say, check, wait, finish, open, runs, thread, settledRuns, button, FAKE } = lib;
const [phase, old, now] = process.argv.slice(2);
const picker = () => lib.lines(FAKE + "picker.jsonl").filter((line) => line.path === "/wake" && line.body).length;

/** The page with this mark, wherever the browser lists it. */
async function marked(mark) {
  for (const target of (await (await fetch("http://127.0.0.1:9222/json")).json()).filter((entry) => entry.type === "page")) {
    const tab = await page({ id: target.id });
    if ((await tab.js("window.boxaTest")) === mark) return tab;
    await tab.detach();
  }
  throw Error("no tab " + mark);
}

async function before() {
  const first = await page();
  await open(first, "Claude in Boxa");
  check(`tab 1 runs the ${old} client`, (await lib.client(first)) === old);
  await lib.write(first, "Written before the switch");
  await first.js('window.boxaTest = "work"');
  const second = await page({ fresh: true });
  await open(second, "Claude on HOST");
  await lib.waitMode(second, "Auto", 15000);
  await lib.choose(second, "Supervised");
  await second.js('window.boxaTest = "host"');
  await second.send("Page.bringToFront");
  await wait(1500);
}

async function after() {
  const tab = await marked("work");
  await tab.send("Page.bringToFront");
  check(`tab 1 still runs the ${old} client without a reload`, (await lib.client(tab)) === old);
  say("draft", await lib.draft(tab), "mode", await lib.mode(tab));
  const id = thread("Claude in Boxa").id;
  const count = runs(id).length;
  const wakes = picker();
  await tab.shot(`stale-${old}-reconnected`);
  await tab.js(lib.EDITOR + ".focus()");
  await tab.enter();
  const sent = await settledRuns(id, count + 1, 20000).then(() => true, () => false);
  say(`send from the stale tab: turns +${runs(id).length - count}, wake requests +${picker() - wakes}, text ${JSON.stringify(lib.messages(id).at(-1).text)}, draft now ${JSON.stringify((await lib.draft(tab)).text)}`);
  check("the stale tab still sends, once", sent && runs(id).length === count + 1);
  // Parts of the page that the old client had not loaded yet.
  tab.requests.length = 0;
  tab.logs.length = 0;
  for (const name of ["Settings", "Usage", "Pull requests"]) {
    await tab.click(button(`^${name}(\\||$)`)).catch((error) => say(name, error.message.slice(0, 80)));
    await wait(2500);
    const broken = tab.requests.filter((request) => /\/assets\/.*\.(js|css)$/.test(request.url) && request.type === "text/html").map((request) => request.url.split("/").pop());
    say(`stale tab, ${name}: ${await tab.js("location.pathname")}, client ${await lib.client(tab)}, mark ${await tab.js("window.boxaTest ?? null")}, scripts answered with the page: ${broken.length}`, broken.slice(0, 4).join(" "));
    say("   ", JSON.stringify((await tab.text()).slice(-220)));
    if (name === "Settings") await tab.shot(`stale-${old}-settings`);
    if (!(await tab.js("window.boxaTest ?? null"))) break;
  }
  say("problems in the browser:", JSON.stringify(tab.logs.slice(0, 6)));

  const host = await marked("host");
  await host.send("Page.bringToFront");
  await wait(1000);
  say(`tab 2 (HOST, Supervised chosen in the ${old} client) before a reload:`, await lib.client(host), await lib.mode(host));
  await host.reload();
  await wait(2500);
  await host.until("!!" + lib.EDITOR, 20000);
  await wait(4000);
  check(`a normal reload brings the ${now} client`, (await lib.client(host)) === now, await lib.client(host));
  say("tab 2 after the reload:", await lib.mode(host), "| session keys", await host.js('Object.keys(sessionStorage).filter((key) => key.startsWith("boxa.")).map((key) => key.split(":")[0])'));
  await tab.reload();
  await wait(5000);
  check(`tab 1 has the ${now} client after a reload`, (await lib.client(tab)) === now, await tab.js("location.pathname"));
}
(async () => { await { before, after }[phase](); await finish(); })().catch((error) => { console.error(error); process.exit(1); });
