// oxlint-disable t3code/no-mock-soup-in-tests -- The socket and the picker's frame are the only fake layers.
// Runs with the context module of issue 10 and the send module installed side by side.
import { ORCHESTRATION_V2_WS_METHODS, type OrchestrationV2Command } from "@t3tools/contracts";
import type * as Context from "effect/Context";
import * as Effect from "effect/Effect";
import { expect, it, vi } from "vite-plus/test";
import { cdp, page, userEvent } from "vite-plus/test/browser";

import { answerRpc, type FakeDriver, PROJECT_ID } from "../../test/fakeEnvironment";
import { installLabTag, installPicker, labSettings } from "./send/testing/picker";
import { CLAUDE_BOXA, openApp, readContextRow, settle } from "./threadContext/testing/app";

vi.mock("../../../../packages/client-runtime/src/connection/driver.ts", async (importOriginal) => {
  const [actual, { fakeDriver }, Layer] = await Promise.all([
    importOriginal<{ readonly ConnectionDriver: Context.Key<unknown, FakeDriver> }>(),
    import("../../test/fakeEnvironment"),
    import("effect/Layer"),
  ]);
  return { ...actual, layer: Layer.succeed(actual.ConnectionDriver, fakeDriver) };
});
vi.mock(import("~/rpc/requestLatencyState"), async (original) => ({
  ...(await original()),
  trackRpcRequestSent: () => {},
}));
vi.mock("./send/frame", () => import("./send/testing/picker"));

it("wakes a Boxa and sends while Claude's context row stays on the 400k scale", async () => {
  using picker = installPicker({
    environment: "environment-render",
    projects: [{ id: PROJECT_ID, sleeping: true, instances: [CLAUDE_BOXA] }],
  });
  using _tag = installLabTag({
    claudeContextDisplayLimit: 400_000,
    ...labSettings(picker.origin),
  });
  const thread = {
    name: "both",
    instanceId: CLAUDE_BOXA,
    usage: {
      usedTokens: 150_000,
      maxTokens: 1_000_000,
      updatedAt: "2026-03-17T19:12:00.000Z",
    },
  };
  // The context fixture answers no command, and one left open blocks the thread's next ones.
  const commands: OrchestrationV2Command[] = [];
  using _server = answerRpc(
    ORCHESTRATION_V2_WS_METHODS.dispatchCommand,
    (command: OrchestrationV2Command) => {
      commands.push(command);
      return Effect.succeed({ sequence: 2_000 + commands.length });
    },
  );
  await using app = await openApp([thread], "2026-03-17T19:13:00.000Z");
  const row = (value: string, bar: string) =>
    settle(() => expect(readContextRow()).toMatchObject({ value, bar }));
  const turns = () => commands.filter(({ type }) => type === "message.dispatch");
  await row("150k / 400k", "bg-warning");
  await expect.element(page.getByText(/This Project's Boxa is asleep/).first()).toBeVisible();

  const wake = picker.holdWakes();
  await userEvent.click(page.getByTestId("composer-editor"));
  await cdp().send("Input.insertText", { text: "both modules" });
  await userEvent.keyboard("{Enter}");
  await settle(() => expect(picker.wakes()).toHaveLength(1));
  app.report({ ...thread, usage: { ...thread.usage, usedTokens: 320_000 } });
  await row("320k / 400k", "bg-error");
  expect(turns()).toEqual([]);

  wake.finish();
  await settle(() => expect(turns()).toHaveLength(1));
  expect(turns()).toMatchObject([{ text: "both modules", threadId: "both" }]);
  expect(picker.wakes()).toHaveLength(1);
  await row("320k / 400k", "bg-error");
});
