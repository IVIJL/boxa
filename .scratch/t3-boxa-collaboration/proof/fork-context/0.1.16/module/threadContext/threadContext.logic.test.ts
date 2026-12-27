import { describe, expect, it } from "vite-plus/test";

import { readBoxaConfig } from "./config";
import { isBoxaClaude, promptCacheOf, scaleUsage } from "./threadContext.logic";

const page = (content: string | null) =>
  ({ querySelector: () => (content === null ? null : { getAttribute: () => content }) }) as never;
const at = Date.parse("2026-03-17T19:12:28.000Z");
const usage = {
  usedTokens: 200_000,
  maxTokens: 1_000_000,
  usedPercentage: 20,
  autoCompactThreshold: 367_000,
  updatedAt: new Date(at).toISOString(),
};

describe("Boxa thread context", () => {
  it.each([
    [null, null],
    ["", null],
    ["[]", null],
    ['{"claudeContextDisplayLimit":-1}', null],
    ['{"claudeContextDisplayLimit":true}', null],
    ["{}", { displayLimit: 400_000 }],
    ['{"claudeContextDisplayLimit":0}', { displayLimit: 0 }],
  ])("reads the page setting %s", (content, expected) => {
    expect(readBoxaConfig(page(content))).toEqual(expected);
  });

  it.each([
    ["claudeAgent", true],
    ["claudeAgent-host", true],
    ["claudeAgent-p0123456789abcdef0123", true],
    ["claudeAgent-p0123", false],
    ["codex-host", false],
    [null, false],
  ])("treats %s as Claude: %s", (instanceId, expected) => {
    expect(isBoxaClaude(instanceId)).toBe(expected);
  });

  it("rescales without touching the provider's numbers", () => {
    const scaled = scaleUsage(usage, 400_000);
    expect(scaled).toEqual({
      usage: { ...usage, maxTokens: 400_000, usedPercentage: 50 },
      tone: "warning",
      modelWindow: 1_000_000,
    });
    expect(usage.maxTokens).toBe(1_000_000);
    expect(scaleUsage({ ...usage, maxTokens: null }, 400_000)).toMatchObject({
      usage: { maxTokens: 400_000 },
      modelWindow: null,
    });
  });

  it.each([
    [{ promptCacheTtlMs: 300_000 }, 300_000, "ttl"],
    [{ promptCacheTtlMs: 3_600_000 }, 3_600_000, "ttl"],
    [{ promptCacheTtlMs: 1 }, 3_600_000, "assumed"],
    [
      { promptCacheTtlMs: 300_000, updatedAt: new Date(at - 1).toISOString() },
      3_600_000,
      "assumed",
    ],
    [
      { promptCacheTtlMs: 300_000, promptCacheExpiresAt: new Date(at + 123_000).toISOString() },
      123_000,
      "expiry",
    ],
  ])("takes the cache expiry from %o", (live, left, source) => {
    expect(promptCacheOf(usage, { updatedAt: usage.updatedAt, ...live })).toEqual({
      expiresAt: at + left,
      source,
    });
  });

  it("shows no countdown without usage", () => {
    expect(promptCacheOf({ ...usage, usedTokens: 0 }, null)).toBeNull();
    expect(promptCacheOf({ ...usage, updatedAt: "" }, null)).toBeNull();
  });
});
