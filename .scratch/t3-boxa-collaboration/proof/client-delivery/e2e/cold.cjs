// The page of a Lab that never had anything before: does it run, with Boxa's settings, without its picker?
const { page, say, check, wait, finish, T3 } = require("./lib.cjs");
(async () => {
  const tab = await page();
  await tab.go(T3 + "/pair#token=" + process.argv[2]);
  await tab.until("location.pathname !== '/pair' && document.body.innerText.length > 60", 30000);
  await wait(3000);
  say(await tab.js("location.pathname"), JSON.stringify((await tab.text()).slice(0, 500)));
  check("settings tag in the page", await tab.js('document.querySelector("meta[name=boxa-lab]")?.content.includes("39831")'));
  check("no compiled Lab in the page", await tab.js('typeof boxaLab === "undefined" && !document.querySelector("script[type=importmap]")'));
  await tab.shot("cold");
  say("problems in the browser:", JSON.stringify(tab.logs));
  await finish();
})().catch((error) => { console.error(error); process.exit(1); });
