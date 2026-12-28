// oxlint-disable t3code/no-mock-soup-in-tests -- The socket and the picker's frame are the only fake layers, as in T3's own ChatView tests.
// Whole sends through T3's real composer. The picker double runs the Lab's own bridge.js.
import {
  ORCHESTRATION_V2_WS_METHODS,
  type OrchestrationV2Command,
} from "@t3tools/contracts/orchestrationV2";
import type * as Context from "effect/Context";
import * as Effect from "effect/Effect";
import { describe, expect, it, vi } from "vite-plus/test";
import { page } from "vite-plus/test/browser";

import { answerRpc, type FakeDriver, rejectPendingCommand } from "../../../test/fakeEnvironment";
import {
  CLAUDE_BOXA,
  CLAUDE_HOST,
  CODEX_BOXA,
  CODEX_HOST,
  ENVIRONMENT_ID,
  modelOf,
  openSendApp,
  pickPermission,
  PROJECT_ID,
  quiet,
  readPermissions,
} from "./testing/app";
import { installLabTag, installPicker, labSettings, type WakeReply } from "./testing/picker";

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
vi.mock("./frame", () => import("./testing/picker"));

const ASLEEP = "This Project's Boxa is asleep. It starts when you send a message.";
const STARTING = "Starting this Project's Boxa…";
const CHANGED = /changed while Boxa was being checked/;
const LEFT = /You left the thread while Boxa was being checked/;
const ALL = [CLAUDE_BOXA, CLAUDE_HOST, CODEX_BOXA, CODEX_HOST];

function openLab(input: { readonly sleeping?: boolean; readonly registered?: boolean } = {}) {
  using stack = new DisposableStack();
  const picker = stack.use(
    installPicker({
      environment: ENVIRONMENT_ID,
      projects:
        input.registered === false
          ? []
          : [{ id: PROJECT_ID, sleeping: input.sleeping === true, instances: ALL }],
    }),
  );
  stack.use(installLabTag(labSettings(picker.origin)));
  const owned = stack.move();
  return { ...picker, [Symbol.dispose]: () => owned.dispose() };
}
const wakeOf = (instance: string, model = modelOf(instance)) => ({
  environment: ENVIRONMENT_ID,
  project: PROJECT_ID,
  instance,
  model,
});
const reads = (text: string) => document.body.textContent.includes(text);
const shows = (text: string | RegExp) => page.getByText(text).first();

describe.each([CLAUDE_BOXA, CODEX_BOXA])("in the Boxa of %s", (instanceId) => {
  it("wakes a sleeping Boxa once and then sends the first message once", async () => {
    using picker = openLab({ sleeping: true });
    await using app = await openSendApp({
      threads: [{ name: `other-${instanceId}`, instanceId }],
      draft: { name: `cold-${instanceId}`, instanceId },
    });
    await expect.element(shows(ASLEEP)).toBeVisible();
    expect(await readPermissions()).toEqual({
      offered: ["Supervised", "Auto-accept edits", "Auto", "Full access"],
      shown: "Full access",
    });
    await app.type("first turn");
    await app.attachImage("shot.png");
    await app.open(`other-${instanceId}`);
    await app.open(`cold-${instanceId}`);
    await quiet();
    expect(picker.wakes()).toEqual([]);
    expect(app.sent()).toEqual([]);

    const wake = picker.holdWakes();
    await app.pressEnter();
    await expect.element(shows(STARTING)).toBeVisible();
    await app.clickSend();
    await app.pressEnter();
    await quiet();
    expect(picker.wakes()).toEqual([wakeOf(instanceId)]);
    expect(app.sent()).toEqual([]);

    wake.finish();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await quiet();
    expect(app.sent()).toEqual([
      {
        kind: "new thread",
        threadId: `cold-${instanceId}`,
        projectId: PROJECT_ID,
        instanceId,
        model: modelOf(instanceId),
        text: "first turn ![shot.png](t3-context://v1/image/image)",
        attachments: 1,
        runtimeMode: "full-access",
      },
    ]);
    expect(picker.wakes()).toHaveLength(1);
    // Nothing else crosses to the picker: a status poll has at most the flag, a wake these four.
    for (const { url, body } of picker.requests) {
      if (url === "/sleep") expect([{}, { preheat: true }]).toContainEqual(body);
      else
        expect(Object.keys(body).toSorted()).toEqual([
          "environment",
          "instance",
          "model",
          "project",
        ]);
    }
  });

  it("checks a running Boxa without a start notice and keeps a lower choice", async () => {
    using picker = openLab();
    const full = `warm-${instanceId}`;
    const lower = `lower-${instanceId}`;
    await using app = await openSendApp({
      threads: [
        { name: full, instanceId },
        { name: lower, instanceId },
      ],
    });
    const wake = picker.holdWakes();
    await app.type("next turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(picker.wakes()).toHaveLength(1));
    await quiet();
    expect(reads(STARTING)).toBe(false);
    expect(reads(ASLEEP)).toBe(false);
    expect(app.sent()).toEqual([]);
    wake.finish();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));

    await app.open(lower);
    await pickPermission("Auto-accept edits");
    await app.open(full);
    expect((await readPermissions()).shown).toBe("Full access");
    await app.open(lower);
    expect((await readPermissions()).shown).toBe("Auto-accept edits");
    await app.type("careful turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(picker.wakes()).toHaveLength(2));
    wake.finish();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(2));
    const model = modelOf(instanceId);
    const turn = { kind: "turn", instanceId, model, attachments: 0 };
    expect(app.sent()).toEqual([
      { ...turn, threadId: full, text: "next turn", runtimeMode: "full-access" },
      { ...turn, threadId: lower, text: "careful turn", runtimeMode: "auto-accept-edits" },
    ]);
    expect(picker.wakes()).toEqual([wakeOf(instanceId), wakeOf(instanceId)]);
  });

  it("keeps the draft after a failed check and sends once when asked again", async () => {
    using picker = openLab({ sleeping: true });
    await using app = await openSendApp({
      threads: [{ name: `failed-${instanceId}`, instanceId }],
    });
    await app.type("keep me");
    await app.attachImage("shot.png");
    const refusals: ReadonlyArray<WakeReply & { readonly error: string }> = [
      { error: "The route of this Project changed." },
      { error: "This model is not available in the Boxa." },
    ];
    for (const [index, refusal] of refusals.entries()) {
      picker.answerWakes(refusal);
      await app.pressEnter();
      await expect.element(shows(refusal.error)).toBeVisible();
      await quiet();
      expect(picker.wakes()).toHaveLength(index + 1);
      expect(app.editor.element().textContent).toContain("keep me");
      await expect.element(page.getByRole("img", { name: "shot.png" })).toBeVisible();
    }
    expect(app.sent()).toEqual([]);
    await vi.waitFor(() => expect(reads(STARTING)).toBe(false));

    picker.answerWakes({ ready: true });
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await quiet();
    expect(app.sent()).toMatchObject([
      { attachments: 1, text: expect.stringContaining("keep me"), runtimeMode: "full-access" },
    ]);
    expect(picker.wakes()).toHaveLength(3);
  });

  describe("drops a check the user has overtaken", () => {
    const model = modelOf(instanceId);

    /** Sends into a held wake, makes the change, and only then lets the wake succeed. */
    async function openStale(by: string) {
      const name = `${by}-${instanceId}`;
      const elsewhere = `elsewhere-${name}`;
      await using stack = new AsyncDisposableStack();
      const picker = stack.use(openLab({ sleeping: true }));
      const wake = picker.holdWakes();
      const app = await openSendApp({
        threads: [{ name: elsewhere, instanceId }],
        draft: { name, instanceId },
      });
      stack.use(app);
      let started = 0;
      const overtake = async (change: () => Promise<unknown> | void, notice = CHANGED) => {
        started += 1;
        await app.pressEnter();
        await vi.waitFor(() => expect(picker.wakes()).toHaveLength(started));
        await change();
        await quiet();
        wake.finish();
        await expect.element(shows(notice)).toBeVisible();
        await quiet();
        expect(app.sent()).toEqual([]);
      };
      const sendsOnce = async (expected: object) => {
        picker.answerWakes({ ready: true });
        await app.pressEnter();
        await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
        await quiet();
        expect(app.sent()).toMatchObject([{ threadId: name, instanceId, model, ...expected }]);
        expect(picker.wakes()).toHaveLength(started + 1);
      };
      const draft = () => app.editor.element().textContent;
      const owned = stack.move();
      return {
        name,
        elsewhere,
        app,
        picker,
        wake,
        overtake,
        sendsOnce,
        draft,
        [Symbol.asyncDispose]: () => owned.disposeAsync(),
      };
    }

    it("by editing the message", async () => {
      await using stale = await openStale("edit");
      const { app, overtake, sendsOnce, draft } = stale;
      await app.type("original");
      await overtake(() => app.type(" edited"));
      await overtake(() => app.attachImage("late.png"));
      expect(draft()).toContain("original edited");
      await sendsOnce({
        text: expect.stringContaining("original edited"),
        attachments: 1,
        runtimeMode: "full-access",
      });
    });

    it("by changing the agent, model or permissions", async () => {
      await using stale = await openStale("select");
      const { app, overtake, sendsOnce, draft } = stale;
      await app.type("original");
      const host = instanceId === CLAUDE_BOXA ? CLAUDE_HOST : CODEX_HOST;
      for (const selection of [
        { instanceId, model: "another-model" },
        { instanceId: host, model },
      ]) {
        await overtake(() => app.pickModel(selection));
        app.pickModel({ instanceId, model });
        await quiet();
      }
      await overtake(() => pickPermission("Supervised"));
      expect(draft()).toContain("original");
      await sendsOnce({ text: "original", runtimeMode: "approval-required" });
    });

    it("by leaving the thread, even when they come back", async () => {
      await using stale = await openStale("leave");
      const { name, elsewhere, app, picker, wake, overtake, draft } = stale;
      await app.type("original");
      await app.open(elsewhere);
      await app.type("other draft");
      await app.open(name);
      await overtake(async () => {
        await app.open(elsewhere);
        await app.open(name);
      }, LEFT);
      await app.pressEnter();
      await vi.waitFor(() => expect(picker.wakes()).toHaveLength(2));
      await app.open(elsewhere);
      wake.finish();
      await expect.element(shows(LEFT)).toBeVisible();
      await quiet();
      expect(app.sent()).toEqual([]);
      expect(draft()).toContain("other draft");
      await app.open(name);
      expect(draft()).toContain("original");
    });
  });

  it.each([false, true])(
    "while T3 declines an approval, a lower mode stops the send (%s)",
    async (lowered) => {
      using picker = openLab();
      const name = `approval-${lowered}-${instanceId}`;
      await using app = await openSendApp({ threads: [{ name, instanceId, approval: true }] });
      const declined = Promise.withResolvers<void>();
      const types: string[] = [];
      using _server = answerRpc(
        ORCHESTRATION_V2_WS_METHODS.dispatchCommand,
        (command: OrchestrationV2Command) => {
          types.push(command.type);
          const accepted = Effect.succeed({ sequence: 1_000 + types.length });
          return command.type === "runtime-request.respond"
            ? Effect.promise(() => declined.promise).pipe(Effect.andThen(accepted))
            : accepted;
        },
      );
      await app.type("do this instead");
      await app.pressEnter();
      await vi.waitFor(() => expect(types).toEqual(["runtime-request.respond"]));
      if (lowered) await pickPermission("Supervised");
      declined.resolve();
      if (lowered) {
        await expect.element(shows("Send again when it's ready.")).toBeVisible();
      } else {
        await vi.waitFor(() => expect(types).toContain("message.dispatch"));
      }
      await quiet();
      expect(types.filter((type) => type === "message.dispatch")).toHaveLength(lowered ? 0 : 1);
      expect(app.editor.element().textContent.includes("do this instead")).toBe(lowered);
      expect(picker.wakes()).toHaveLength(1);
    },
  );

  it("restores text and picture when permissions are lowered during the upload", async () => {
    using picker = openLab();
    const name = `upload-${instanceId}`;
    // T3 locks the picker while it starts a new thread, but not in a thread that exists.
    await using app = await openSendApp({ threads: [{ name, instanceId }] });
    const finishUpload = app.holdUploads();
    await app.type("with a picture");
    await app.attachImage("shot.png");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.editor.element().textContent).toBe(""));
    await pickPermission("Supervised");
    finishUpload();
    await expect.element(shows(/Permissions changed before the message left/)).toBeVisible();
    await quiet();
    expect(app.sent()).toEqual([]);
    expect(app.editor.element().textContent).toContain("with a picture");
    await expect.element(page.getByRole("img", { name: "shot.png" })).toBeVisible();
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await quiet();
    expect(app.sent()).toMatchObject([
      {
        text: expect.stringContaining("with a picture"),
        attachments: 1,
        runtimeMode: "approval-required",
      },
    ]);
    expect(picker.wakes()).toHaveLength(2);
  });

  it("leaves a failure of T3's own send to T3", async () => {
    using picker = openLab();
    await using app = await openSendApp({
      threads: [{ name: `rejected-${instanceId}`, instanceId }],
      holdTurns: true,
    });
    await app.type("server refuses");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await rejectPendingCommand("The server refused this turn.");
    await expect.element(shows(/The server refused this turn/)).toBeVisible();
    await quiet();
    expect(app.sent()).toHaveLength(1);
    expect(picker.wakes()).toHaveLength(1);
    expect(app.editor.element().textContent).toContain("server refuses");
  });
});

/** One look opens the menu and closes it again, which alone can take the default second. */
const permissionsBecome = (expected: object) =>
  vi.waitFor(async () => expect(await readPermissions()).toMatchObject(expected), 10_000);

describe.each([CLAUDE_HOST, CODEX_HOST])("on HOST with %s", (instanceId) => {
  it("starts a registered Project in Auto, asks again before sending and obeys Supervised", async () => {
    using picker = openLab({ sleeping: true });
    const chosen = `supervised-${instanceId}`;
    await using app = await openSendApp({
      threads: [{ name: chosen, instanceId }],
      draft: { name: `auto-${instanceId}`, instanceId },
    });
    await permissionsBecome({
      offered: ["Supervised", "Auto"],
      shown: "Auto",
    });
    expect(reads(ASLEEP)).toBe(false);
    await app.type("host turn");
    picker.setOffline(true);
    await app.pressEnter();
    await expect.element(shows(/picker|Panel Boxy/)).toBeVisible();
    expect(app.sent()).toEqual([]);
    expect(app.editor.element().textContent).toContain("host turn");
    // Without the picker nothing vouches for the Project, so its default Auto is gone too.
    await permissionsBecome({ shown: "Supervised" });
    picker.setOffline(false);
    window.dispatchEvent(new Event("focus"));
    await permissionsBecome({ shown: "Auto" });
    await quiet();
    const before = picker.requests.length;
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    expect(picker.requests.slice(before)).toContainEqual({ url: "/sleep", body: {} });

    await app.open(chosen);
    await permissionsBecome({ shown: "Auto" });
    await pickPermission("Supervised");
    picker.setOffline(true);
    await app.type("careful turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(2));
    expect(app.sent()).toMatchObject([
      { text: "host turn", instanceId, runtimeMode: "auto" },
      { text: "careful turn", instanceId, runtimeMode: "approval-required" },
    ]);
    expect(picker.wakes()).toEqual([]);
  });

  it("gives an unregistered Project Auto only where the user picks it", async () => {
    using picker = openLab({ registered: false });
    const granted = `granted-${instanceId}`;
    const plain = `plain-${instanceId}`;
    await using app = await openSendApp({
      threads: [
        { name: granted, instanceId },
        { name: plain, instanceId },
      ],
    });
    expect(await readPermissions()).toEqual({
      offered: ["Supervised", "Auto"],
      shown: "Supervised",
    });
    await pickPermission("Auto");
    await app.open(plain);
    expect((await readPermissions()).shown).toBe("Supervised");
    await app.type("plain turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(1));
    await app.open(granted);
    expect((await readPermissions()).shown).toBe("Auto");
    await app.type("granted turn");
    await app.pressEnter();
    await vi.waitFor(() => expect(app.sent()).toHaveLength(2));
    expect((await readPermissions()).shown).toBe("Auto");
    expect(app.sent()).toMatchObject([
      { threadId: plain, runtimeMode: "approval-required" },
      { threadId: granted, runtimeMode: "auto" },
    ]);
    expect(picker.wakes()).toEqual([]);
  });
});

describe("text that goes out as the reason of a refusal", () => {
  it.each([
    ["alone", "", ""],
    ["with more text typed meanwhile", " and that", "and that"],
  ])("leaves the draft although permissions were lowered, %s", async (kind, added, left) => {
    using picker = openLab();
    const name = `reason-${kind.length}`;
    await using app = await openSendApp({
      threads: [{ name, instanceId: CLAUDE_HOST, approval: "feedback" }],
    });
    await permissionsBecome({ shown: "Auto" });
    const answered = Promise.withResolvers<void>();
    const commands: OrchestrationV2Command[] = [];
    using _server = answerRpc(
      ORCHESTRATION_V2_WS_METHODS.dispatchCommand,
      (command: OrchestrationV2Command) => {
        commands.push(command);
        return Effect.promise(() => answered.promise).pipe(Effect.as({ sequence: 1_000 }));
      },
    );
    await app.type("do this");
    await app.pressEnter();
    await vi.waitFor(() => expect(commands).toHaveLength(1));
    await pickPermission("Supervised");
    if (added) await app.type(added);
    expect(app.editor.element().textContent).toBe(`do this${added}`);
    answered.resolve();
    await vi.waitFor(() => expect(app.editor.element().textContent).toBe(left));
    await quiet();
    expect(commands).toMatchObject([{ type: "runtime-request.respond", feedback: "do this" }]);
    expect((await readPermissions()).shown).toBe("Supervised");
    expect(picker.wakes()).toEqual([]);
  });
});
