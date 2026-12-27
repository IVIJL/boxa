import { describe, expect, it } from "vite-plus/test";

import { parseBoxaSendConfig } from "./config";
import {
  allowedModes,
  defaultMode,
  instanceKind,
  lowestOf,
  resolveMode,
  scopeKey,
  type PickerSnapshot,
} from "./policy";

const BOXA = "claudeAgent-p0123456789abcdef0123";
const OTHER_BOXA = "claudeAgent-pffffffffffffffffffff";
const HOST = "claudeAgent-host";
const config = { picker: "http://127.0.0.1:39831", boxaFullAccess: true, hostAuto: true };
const snapshot: PickerSnapshot = {
  environment: "env",
  projects: [{ id: "project", sleeping: false, instances: [BOXA] }],
};
const at = (instance: string, project: string | null = "project", environment = "env") => ({
  environment,
  project,
  instance,
});
const ALL = ["approval-required", "auto-accept-edits", "auto", "full-access"] as const;

describe("parseBoxaSendConfig", () => {
  const broken = { picker: null, boxaFullAccess: false, hostAuto: false };
  it.each([
    ["no tag", null, null],
    ["a tag for another module", '{"claudeContextDisplayLimit":400000}', null],
    ["an unreadable tag", "{", broken],
    ["a tag that is no object", "7", broken],
    ["broken settings", '{"send":true}', broken],
    ["a picker elsewhere", '{"send":{"picker":"https://example.com"}}', broken],
    ["a picker with a path", '{"send":{"picker":"http://127.0.0.1:39831/x"}}', broken],
    [
      "complete settings",
      '{"send":{"picker":"http://127.0.0.1:39831","boxaRuntimeMode":"full-access","hostComposerMode":"auto"}}',
      config,
    ],
  ])("reads %s", (_name, content, expected) => {
    expect(parseBoxaSendConfig(content)).toEqual(expected);
  });
});

describe("instanceKind", () => {
  it.each([
    [BOXA, "boxa"],
    ["codex-p0123456789abcdef0123", "boxa"],
    [HOST, "host"],
    ["codex-host", "host"],
    ["claudeAgent", "other"],
    ["claudeAgent-host-2", "other"],
    ["claudeAgent-p0123", "other"],
    ["opencode-host", "other"],
    [null, "other"],
  ] as const)("reads %s as %s", (instance, kind) => {
    expect(instanceKind(instance)).toBe(kind);
  });
});

describe("the modes on offer", () => {
  it.each([
    ["the registered Boxa", at(BOXA), ALL, "full-access"],
    ["a Boxa of another Project", at(OTHER_BOXA), ["approval-required"], "approval-required"],
    ["another Project", at(BOXA, "elsewhere"), ["approval-required"], "approval-required"],
    ["no Project", at(BOXA, null), ["approval-required"], "approval-required"],
    [
      "another environment",
      at(BOXA, "project", "env-2"),
      ["approval-required"],
      "approval-required",
    ],
    ["HOST in a registered Project", at(HOST), ["approval-required", "auto"], "auto"],
    [
      "HOST in another Project",
      at(HOST, "elsewhere"),
      ["approval-required", "auto"],
      "approval-required",
    ],
    ["HOST without a Project", at(HOST, null), ["approval-required", "auto"], "approval-required"],
  ] as const)("in %s", (_name, target, offered, fallback) => {
    expect(allowedModes(config, snapshot, target, ALL)).toEqual(offered);
    expect(defaultMode(config, snapshot, target)).toBe(fallback);
  });

  it("follow what the provider supports", () => {
    expect(allowedModes(config, snapshot, at(BOXA), ["approval-required", "auto"])).toEqual([
      "approval-required",
      "auto",
    ]);
    expect(allowedModes(config, snapshot, at(HOST), ["full-access"])).toEqual([
      "approval-required",
    ]);
    expect(allowedModes(config, snapshot, at(BOXA), undefined)).toEqual(ALL);
  });

  it("stay at Supervised where the Lab does not ask for more", () => {
    const strict = { ...config, boxaFullAccess: false, hostAuto: false };
    expect(allowedModes(strict, snapshot, at(BOXA), ALL)).toEqual(["approval-required"]);
    expect(defaultMode(strict, snapshot, at(HOST))).toBe("approval-required");
  });
});

describe("resolveMode", () => {
  const allowed = ALL;
  it.each([
    [
      "the default",
      { fallback: "full-access", saved: null, autoGranted: false, allowed },
      "full-access",
    ],
    [
      "a lower choice",
      { fallback: "full-access", saved: "auto", autoGranted: false, allowed },
      "auto",
    ],
    [
      "no saved raise",
      { fallback: "approval-required", saved: "auto", autoGranted: false, allowed },
      "approval-required",
    ],
    ["a grant", { fallback: "approval-required", saved: null, autoGranted: true, allowed }, "auto"],
    [
      "a lower choice before a grant",
      { fallback: "auto", saved: "approval-required", autoGranted: true, allowed },
      "approval-required",
    ],
    [
      "Supervised for a mode no longer on offer",
      { fallback: "full-access", saved: null, autoGranted: true, allowed: ["approval-required"] },
      "approval-required",
    ],
  ] as const)("gives %s", (_name, input, expected) => {
    expect(resolveMode(input)).toBe(expected);
  });
});

it("takes the lowest of several places, and none from places without a choice", () => {
  expect(lowestOf([null, "full-access", "auto", null])).toBe("auto");
  expect(lowestOf(["auto-accept-edits", "approval-required"])).toBe("approval-required");
  expect(lowestOf([null, null])).toBeNull();
});

it("keeps every part of a scope apart", () => {
  const scope = { ...at(HOST), thread: "thread" };
  const others = [
    { ...scope, environment: "env-2" },
    { ...scope, project: "elsewhere" },
    { ...scope, project: null },
    { ...scope, thread: "thread-2" },
    { ...scope, instance: "codex-host" },
  ];
  expect(new Set([scope, ...others].map(scopeKey)).size).toBe(6);
});
