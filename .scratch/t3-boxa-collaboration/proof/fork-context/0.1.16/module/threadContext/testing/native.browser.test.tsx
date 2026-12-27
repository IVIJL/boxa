// oxlint-disable t3code/no-mock-soup-in-tests -- The socket is the only fake layer, as in T3's own ChatView tests.
// Runs on a stock checkout too: without the Boxa meta tag both must render the same row.
import type * as Context from "effect/Context";
import { expect, it, vi } from "vite-plus/test";

import type { FakeDriver } from "../../../../test/fakeEnvironment";
import {
  cacheRows,
  CLAUDE_BOXA,
  CODEX_BOXA,
  contextRow,
  openApp,
  readContextRow,
  settle,
} from "./app";

vi.mock(
  "../../../../../../packages/client-runtime/src/connection/driver.ts",
  async (importOriginal) => {
    const [actual, { fakeDriver }, Layer] = await Promise.all([
      importOriginal<{ readonly ConnectionDriver: Context.Key<unknown, FakeDriver> }>(),
      import("../../../../test/fakeEnvironment"),
      import("effect/Layer"),
    ]);
    return { ...actual, layer: Layer.succeed(actual.ConnectionDriver, fakeDriver) };
  },
);
vi.mock(import("~/rpc/requestLatencyState"), async (original) => ({
  ...(await original()),
  trackRpcRequestSent: () => {},
}));

const usage = {
  usedTokens: 320_000,
  maxTokens: 1_000_000,
  autoCompactThreshold: 367_000,
  promptCacheTtlMs: 300_000,
  updatedAt: "2026-03-17T19:12:28.000Z",
};

it("shows T3's own context row without the Boxa meta tag", async () => {
  await using app = await openApp(
    [
      { name: "claude", instanceId: CLAUDE_BOXA, usage },
      { name: "codex", instanceId: CODEX_BOXA, usage: { ...usage, usedTokens: 850_000 } },
    ],
    "2026-03-17T19:13:28.000Z",
  );
  await settle(() =>
    expect(readContextRow()).toMatchObject({
      label: "Context: 32% used",
      value: "320k / 1m",
      bar: "bg-muted-foreground",
      text: "plain",
    }),
  );
  expect(cacheRows()).toEqual([]);
  console.log(`NATIVE claude ${contextRow()!.closest("section")!.outerHTML}`);

  await app.open("codex");
  await settle(() =>
    expect(readContextRow()).toMatchObject({
      label: "Context: 85% used",
      value: "850k / 1m",
      bar: "bg-warning",
      text: "text-warning-foreground",
    }),
  );
  expect(cacheRows()).toEqual([]);
  console.log(`NATIVE codex ${contextRow()!.closest("section")!.outerHTML}`);
});
