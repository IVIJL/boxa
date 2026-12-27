// What each client offers for each kind of thread, for a comparison of both. offers.cjs KIND
const lib = require("./lib.cjs");
const { wait, open, knownMode, offered, sleep, NOTICE, fs, OUT } = lib;
const kind = process.argv[2];
lib.runParts(kind, {
  async offers(tab) {
    sleep("second");
    const found = {};
    for (const title of ["Claude in Boxa", "Codex in Boxa", "Claude on HOST", "Codex on HOST", "Claude asleep"]) {
      await open(tab, title);
      await knownMode(tab, title);
      const modes = await offered(tab);
      await tab.click('[...document.querySelectorAll("[data-chat-provider-model-picker]")].find((e) => e.getBoundingClientRect().width)');
      await wait(1200);
      const providers = await tab.js(`[...document.querySelectorAll("[data-model-picker-provider]")].map((e) => { const button = e.querySelector("button"); return [e.dataset.modelPickerProvider, button?.getAttribute("aria-label"), !button || button.disabled || button.getAttribute("aria-disabled") === "true"]; })`);
      if (title === "Claude in Boxa") await tab.shot("providers-" + kind);
      await tab.escape();
      await wait(500);
      found[title] = { modes, providers };
    }
    found.notice = await tab.js(`${NOTICE} || document.body.innerText.includes("Boxa spí")`);
    lib.check("providers and the sleep notice were found", found.notice && Object.values(found).every((entry) => entry === true || entry.providers.length > 0), found);
    fs.writeFileSync(`${OUT}offers-${kind}.json`, JSON.stringify(found, null, 1) + "\n");
  },
}, ["offers"]).catch((error) => { console.error(error); process.exit(1); });
