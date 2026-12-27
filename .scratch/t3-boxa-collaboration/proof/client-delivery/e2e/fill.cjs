// The user's own work in today's compiled Lab: a message with a picture, an unsent draft with a picture,
// preferences of this browser, and a read thread.
const lib = require("./lib.cjs");
const { page, say, check, wait, finish, open, write, attach, draft, settledRuns, runs, T3, HOME } = lib;
(async () => {
  const tab = await page();
  await lib.signIn(tab);
  check("today's Lab serves its compiled client", (await lib.client(tab)) === "compiled");
  const image = lib.picture(HOME + "/picture.png");
  const id = await open(tab, "Claude in Boxa");
  const before = runs(id).length;
  await attach(tab, image);
  await write(tab, "Message with a picture");
  await tab.enter();
  await settledRuns(id, before + 1);
  check("message with a picture sent", lib.messages(id).at(-1).attachments.length === 1, lib.messages(id).at(-1).text);
  await tab.go(T3 + "/settings/appearance");
  await tab.until('/Theme/.test(document.body.innerText)');
  await wait(800);
  await tab.click(lib.button("^Use dark mode"));
  await tab.until('document.documentElement.className.includes("dark") || document.documentElement.dataset.theme?.includes("dark")', 5000).catch(() => {});
  say("page theme", await tab.js('document.documentElement.className'), await tab.js('localStorage.getItem("t3code:theme")'));
  await tab.shot("fill-appearance");
  await open(tab, "Finished work");
  await lib.waitMode(tab, "Full access", 20000);
  await lib.choose(tab, "Supervised");
  await open(tab, "Codex in Boxa");
  await attach(tab, image);
  await write(tab, "Unsent draft of the user");
  await wait(1500); // T3 saves drafts a moment later
  say("draft", await draft(tab));
  await tab.shot("fill-draft");
  await finish();
})().catch((error) => { console.error(error); process.exit(1); });
