// oxlint-disable t3code/no-mock-soup-in-tests -- The socket is the only fake layer, as in T3's own ChatView tests.
// Runs on a stock checkout and on the extended one without the Lab's tag. Both must print the same.
import type * as Context from "effect/Context";
import { expect, it, vi } from "vite-plus/test";

import type { FakeDriver } from "../../../../test/fakeEnvironment";
import {
  CLAUDE_BOXA,
  CLAUDE_HOST,
  CODEX_BOXA,
  CODEX_HOST,
  openSendApp,
  readPermissions,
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

it.each([CLAUDE_BOXA, CLAUDE_HOST, CODEX_BOXA, CODEX_HOST])(
  "without the Lab's tag T3 sends to %s as it always does",
  async (instanceId) => {
    await using app = await openSendApp({
      threads: [{ name: `native-${instanceId}`, instanceId }],
      draft: { name: `native-draft-${instanceId}`, instanceId },
    });
    const draft = await readPermissions();
    await app.open(`native-${instanceId}`);
    const thread = await readPermissions();
    await app.type("next turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await app.open(`native-draft-${instanceId}`);
    await app.type("first turn");
    await app.attachImage("shot.png");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(2));
    expect(document.querySelector("iframe[title='Boxa picker']")).toBeNull();
    // run.sh compares this line between both trees.
    console.log(`NATIVE ${JSON.stringify({ instanceId, draft, thread, sent: app.sent() })}`);
  },
);
