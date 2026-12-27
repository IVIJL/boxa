// oxlint-disable t3code/no-mock-soup-in-tests -- The socket is the only fake layer, as in T3's own ChatView tests.
import type * as Context from "effect/Context";
import { expect, it, vi } from "vite-plus/test";
import { page, userEvent } from "vite-plus/test/browser";

import type { FakeDriver } from "../../../test/fakeEnvironment";
import { fakeTimers, render } from "../../../test/render";
import { BoxaThreadContext } from "./BoxaThreadContext";
import {
  cacheRows,
  CLAUDE_BOXA,
  CLAUDE_HOST,
  CLAUDE_OTHER,
  CODEX_BOXA,
  contextRow,
  openApp,
  readContextRow,
  settle,
} from "./testing/app";

vi.mock(
  "../../../../../packages/client-runtime/src/connection/driver.ts",
  async (importOriginal) => {
    const [actual, { fakeDriver }, Layer] = await Promise.all([
      importOriginal<{ readonly ConnectionDriver: Context.Key<unknown, FakeDriver> }>(),
      import("../../../test/fakeEnvironment"),
      import("effect/Layer"),
    ]);
    return { ...actual, layer: Layer.succeed(actual.ConnectionDriver, fakeDriver) };
  },
);
vi.mock(import("~/rpc/requestLatencyState"), async (original) => ({
  ...(await original()),
  trackRpcRequestSent: () => {},
}));

function enableBoxa(content = '{"claudeContextDisplayLimit":400000}'): Disposable {
  const meta = document.createElement("meta");
  meta.name = "boxa-lab";
  meta.content = content;
  document.head.append(meta);
  return { [Symbol.dispose]: () => meta.remove() };
}

const REPORTED = "2026-03-17T19:12:00.000Z";
const NOW = "2026-03-17T19:13:00.000Z";
const usage = {
  usedTokens: 149_999,
  maxTokens: 1_000_000,
  autoCompactThreshold: 367_000,
  promptCacheTtlMs: 3_600_000,
  updatedAt: REPORTED,
};
const boxa = (patch: object = {}) => ({
  name: "boxa",
  instanceId: CLAUDE_BOXA,
  usage: { ...usage, ...patch },
});
const shows = (expected: object) => settle(() => expect(readContextRow()).toMatchObject(expected));

it("scales Claude to 400k and turns yellow at 150k and red at 80%", async () => {
  using _boxa = enableBoxa();
  await using app = await openApp([boxa()], NOW);
  await shows({
    label: "Context: 37% used",
    value: "150k / 400k",
    width: "max(37%, 6px)",
    tick: "clamp(0.5px, 91.75%, 100% - 0.5px)",
    bar: "bg-success",
    text: "text-success-foreground",
  });
  const green = readContextRow()!.painted;

  app.report(boxa({ usedTokens: 150_000 }));
  await shows({ label: "Context: 37% used", bar: "bg-warning", text: "text-warning-foreground" });
  const yellow = readContextRow()!.painted;

  app.report(boxa({ usedTokens: 319_999 }));
  await shows({ label: "Context: 79% used", value: "320k / 400k", bar: "bg-warning" });

  app.report(boxa({ usedTokens: 320_000 }));
  await shows({ label: "Context: 80% used", bar: "bg-error", text: "text-error-foreground" });
  const red = readContextRow()!.painted;
  expect(new Set([green, yellow, red]).size).toBe(3);

  app.report(boxa({ usedTokens: 408_000 }));
  await shows({ label: "Context: 100% used", value: "408k / 400k", bar: "bg-error" });

  app.report(boxa({ usedTokens: 100_000, maxTokens: 200_000 }));
  await shows({ label: "Context: 50% used", value: "100k / 200k", bar: "bg-success" });
  expect(cacheRows()).toHaveLength(1);
});

it("keeps the provider's numbers in the tooltip", async () => {
  using _boxa = enableBoxa();
  await using _app = await openApp([boxa({ usedTokens: 320_000 })], NOW);
  await shows({ label: "Context: 80% used" });
  await userEvent.hover(contextRow()!);
  await expect.element(page.getByText("320,000 of 400,000 tokens")).toBeVisible();
  await expect.element(page.getByText(/367/)).toBeVisible();
  await expect.element(page.getByText("Boxa scale, model window 1m")).toBeVisible();
});

it("changes only Claude in a Boxa or on HOST, and drops the old thread's countdown", async () => {
  using _boxa = enableBoxa();
  await using app = await openApp(
    [
      boxa({ promptCacheTtlMs: 300_000 }),
      {
        name: "host",
        instanceId: CLAUDE_HOST,
        usage: { ...usage, updatedAt: "2026-03-17T18:42:00.000Z" },
      },
      { name: "codex", instanceId: CODEX_BOXA, usage: { ...usage, usedTokens: 320_000 } },
      { name: "other", instanceId: CLAUDE_OTHER, usage: { ...usage, usedTokens: 320_000 } },
      { name: "empty", instanceId: CLAUDE_BOXA, usage: null },
    ],
    NOW,
  );
  await shows({ value: "150k / 400k" });
  await settle(() =>
    expect(cacheRows()).toEqual([expect.stringMatching(/^Cache \(est\.\): 4 min/)]),
  );

  await app.open("host");
  await settle(() => expect(cacheRows()).toEqual([expect.stringMatching(/: 29 min/)]));
  expect(readContextRow()).toMatchObject({ value: "150k / 400k" });

  const native = {
    label: "Context: 32% used",
    value: "320k / 1m",
    bar: "bg-muted-foreground",
    text: "plain",
  };
  await app.open("codex");
  await shows(native);
  expect(cacheRows()).toEqual([]);
  await app.open("other");
  await shows(native);
  expect(cacheRows()).toEqual([]);
  await app.open("empty");
  await settle(() => expect(contextRow()).toBeNull());
  expect(cacheRows()).toEqual([]);
});

it("counts the cache down to its expiry and restarts on a new report", async () => {
  using _boxa = enableBoxa();
  await using app = await openApp([boxa({ promptCacheTtlMs: 300_000 })], NOW);
  const cacheReads = (pattern: RegExp) =>
    settle(() => expect(cacheRows()).toEqual([expect.stringMatching(pattern)]));
  await cacheReads(/: 4 min · /);
  vi.advanceTimersByTime(3 * 60_000);
  await cacheReads(/: 1 min · /);
  vi.advanceTimersByTime(75_000);
  await cacheReads(/: Just expired$/);
  vi.advanceTimersByTime(2 * 60_000);
  await cacheReads(/: Expired 2 min ago$/);

  // An explicit expiry wins over the lifetime, an unknown lifetime falls back to an hour.
  const later = "2026-03-17T19:19:00.000Z";
  app.report(boxa({ promptCacheExpiresAt: "2026-03-17T19:39:00.000Z", updatedAt: later }));
  await cacheReads(/: 20 min · /);
  app.report(boxa({ promptCacheTtlMs: 7_000, updatedAt: later }));
  await cacheReads(/: 60 min · /);
});

it("ignores a cache report older than the compaction on screen", async () => {
  using _boxa = enableBoxa();
  await using _app = await openApp(
    [
      {
        ...boxa({ promptCacheTtlMs: 300_000, updatedAt: "2026-03-17T18:00:00.000Z" }),
        compactedAt: "2026-03-17T19:03:00.000Z",
      },
    ],
    NOW,
  );
  await shows({ value: "20k / 400k", bar: "bg-success" });
  expect(cacheRows()).toEqual([expect.stringMatching(/: 50 min/)]);
});

it("keeps T3's scale with a zero limit", async () => {
  using _boxa = enableBoxa('{"claudeContextDisplayLimit":0}');
  await using _app = await openApp([boxa({ usedTokens: 320_000 })], NOW);
  await shows({ value: "320k / 1m", bar: "bg-muted-foreground", text: "plain" });
  expect(cacheRows()).toHaveLength(1);
});

it("stops its clock on unmount", async () => {
  using _boxa = enableBoxa();
  // oxlint-disable-next-line t3code/no-frame-waits-in-browser-tests -- render() needs real timeouts.
  using _timers = fakeTimers({
    toFake: ["Date", "setInterval", "clearInterval"],
    now: Date.parse(NOW),
  });
  const before = vi.getTimerCount();
  await using screen = await render(
    <BoxaThreadContext
      usage={{ ...usage, usedPercentage: 15 } as never}
      live={usage}
      providerInstanceId={CLAUDE_BOXA}
    />,
  );
  expect(vi.getTimerCount()).toBe(before + 1);
  await screen.unmount();
  expect(vi.getTimerCount()).toBe(before);
});
