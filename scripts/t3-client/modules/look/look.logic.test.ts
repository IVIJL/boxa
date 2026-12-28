import { DEFAULT_CLIENT_SETTINGS } from "@t3tools/contracts/settings";
import { expect, it } from "vite-plus/test";

import { resolveThreadDetailsVisibility } from "../../components/chat/threadDetailsItems";
import compiledLab from "../testing/compiled.js.txt?raw";
import { seedLook } from "./look";

const SETTINGS = "t3code:client-settings:v1";
const PREFERENCES = {
  showBranch: true,
  showUsageLimits: true,
  showContextWindow: true,
  showRemaining: true,
  keepComposerContext: true,
};
const page = (change: object = {}) => JSON.stringify({ look: { ...PREFERENCES, ...change } });

function browser(settings?: string) {
  const stored = new Map(settings === undefined ? [] : [[SETTINGS, settings]]);
  const storage = {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
  } as Storage;
  return {
    storage: () => storage,
    settings: () => JSON.parse(stored.get(SETTINGS) ?? "null"),
    change: (next: object) =>
      stored.set(SETTINGS, JSON.stringify({ ...JSON.parse(stored.get(SETTINGS)!), ...next })),
    copy: () => [...stored],
  };
}

/** Runs the function of the compiled Lab that does the same, from its own source. */
function startCompiledLab({ storage }: ReturnType<typeof browser>, preferences: object) {
  const source = /^ {2}function seedAppearance\(\) \{[\s\S]*?^ {2}\}$/m.exec(compiledLab)![0];
  new Function("defaults", "localStorage", `${source}; seedAppearance();`)(preferences, storage());
}

it("starts a new browser with the configured look, which T3 then shows", () => {
  const lab = browser();
  seedLook(page({ showBranch: false }), lab.storage);
  expect(lab.settings()).toEqual({
    persistComposerContextStrip: true,
    usageLimitsShowUsed: false,
    threadDetailsItems: { branch: false, usage: true, context: true },
  });
  expect(
    resolveThreadDetailsVisibility({ ...DEFAULT_CLIENT_SETTINGS, ...lab.settings() }),
  ).toMatchObject({ branch: false, usage: true, context: true });
});

it("keeps a later choice through reloads and both clients, until the configuration changes", () => {
  const lab = browser('{"wordWrap":true,"threadDetailsItems":{"tasks":true}}');
  seedLook(page(), lab.storage);
  expect(lab.settings()).toMatchObject({
    wordWrap: true,
    threadDetailsItems: { tasks: true, context: true },
  });
  lab.change({ usageLimitsShowUsed: true, threadDetailsItems: { context: false } });
  const chosen = lab.copy();
  seedLook(page(), lab.storage);
  startCompiledLab(lab, PREFERENCES);
  seedLook(page(), lab.storage);
  expect(lab.copy()).toEqual(chosen);

  seedLook(page({ keepComposerContext: false }), lab.storage);
  expect(lab.settings()).toMatchObject({
    persistComposerContextStrip: false,
    threadDetailsItems: { context: true },
  });
});

it("writes what the compiled Lab writes and does not repeat its start", () => {
  const [compiled, client] = [browser(), browser()];
  startCompiledLab(compiled, PREFERENCES);
  seedLook(page(), client.storage);
  expect(client.copy()).toEqual(compiled.copy());
});

it.each([
  [null, undefined],
  ["{", undefined],
  ["{}", undefined],
  [page({ showBranch: "yes" }), undefined],
  [page(), "not json"],
  [page(), "[]"],
])("leaves T3 alone with the page %s over the settings %s", (content, settings) => {
  const lab = browser(settings);
  const before = lab.copy();
  seedLook(content, lab.storage);
  expect(lab.copy()).toEqual(before);
  seedLook(content, () => {
    throw new Error("storage is off");
  });
});
