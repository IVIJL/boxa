// What a user finds after a switch, read from the page. look.cjs NAME compiled|candidate
const lib = require("./lib.cjs");
const { page, say, check, wait, finish, open, draft, fs, OUT, T3 } = lib;
const [name, kind] = process.argv.slice(2);
(async () => {
  const tab = await page();
  await tab.go(T3 + "/");
  await wait(4000);
  if ((await tab.js("location.pathname")) === "/pair") say("the browser had to sign in again"), await lib.signIn(tab);
  else say("the browser is still signed in");
  check(`the page is the ${kind} client`, (await lib.client(tab)) === kind, await lib.client(tab));
  // Either client empties the branch of T3's own "New thread" draft for a moment and fills it in again.
  await tab.until('Object.values(JSON.parse(localStorage.getItem("t3code:composer-drafts:v1") ?? "{}").state?.draftThreadsByThreadKey ?? {}).some((draft) => draft.branch)', 10000);
  const view = {};
  view.sidebar = await tab.js('[...document.querySelectorAll("[data-sidebar=content] *")].filter((e) => !e.children.length && e.textContent.trim()).map((e) => e.textContent.trim()).filter((text) => /^(Claude|Codex|New thread|Settled|sample|second|\\d+$)/.test(text))');
  await open(tab, "Claude in Boxa");
  view.texts = (await tab.text()).split("\n").filter((line) => /First message|Message with a picture|Answer from|^\d+:\d\d [AP]M$/.test(line));
  view.picture = await tab.until('[...document.querySelectorAll("img")].filter((e) => e.src.includes("/api/assets/") && e.naturalWidth).map((e) => [e.naturalWidth, e.naturalHeight]).pop()').catch(() => "missing");
  view.mode = await lib.mode(tab);
  await tab.shot(name + "-thread");
  await open(tab, "Finished work", { ready: 4000 });
  view.settled = (await tab.text()).split("\n").filter((line) => /First message to Finished/.test(line));
  view.lowerMode = await lib.mode(tab); // fill.cjs chose Supervised there in today's Lab
  await open(tab, "Codex in Boxa");
  view.draft = await draft(tab);
  await tab.shot(name + "-draft");
  view.dark = await tab.js('document.documentElement.classList.contains("dark")');
  view.storage = await tab.js('Object.fromEntries(Object.entries(localStorage).sort())');
  await open(tab, "Claude on HOST");
  await wait(2500);
  view.hostMode = await lib.mode(tab);
  fs.writeFileSync(OUT + name + ".view.json", JSON.stringify(view, null, 1));
  const { storage, ...shown } = view;
  say(JSON.stringify(shown));
  say("localStorage keys", Object.keys(storage).join(" "));
  say("problems in the browser:", JSON.stringify(tab.logs));
  await finish();
})().catch((error) => { console.error(error); process.exit(1); });
