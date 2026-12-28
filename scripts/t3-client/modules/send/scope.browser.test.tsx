// oxlint-disable t3code/no-mock-soup-in-tests -- Only the frame is fake. It runs the Lab's own bridge.js.
// What the hooks decide for each scope. Whole sends are in send.browser.test.tsx.
import type { EnvironmentId, ThreadId } from "@t3tools/contracts/baseSchemas";
import * as Effect from "effect/Effect";
import * as AtomRegistry from "effect/reactivity/AtomRegistry";
import { describe, expect, it, vi } from "vite-plus/test";

import {
  addPreparingComposerImages,
  cancelPreparingComposerImages,
  holdComposerSend,
} from "../../components/chat/preparingComposerImages";
import {
  COMPOSER_DRAFT_STORAGE_KEY,
  DraftId,
  useComposerDraftStore,
} from "../../composerDraftStore";
import { render } from "../../../test/render";
import { guardThreadCommands } from "./commands";
import { type BoxaSend, useBoxaProviders, useBoxaSend } from "./index";
import type { RuntimeMode, ServerProvider } from "./t3";
import { drainMessages, installLabTag, installPicker, labSettings } from "./testing/picker";

vi.mock("./frame", () => import("./testing/picker"));

const BOXA = "claudeAgent-p0123456789abcdef0123";
const HOST = "claudeAgent-host";
const SUPERVISED = "approval-required";

let threads = 0;
const drafts = () => useComposerDraftStore.getState();
const draftOf = (thread: string) => drafts().getComposerDraft(DraftId.make(thread));
const compiledLabKey = (thread: string) =>
  `boxa.supervised:${JSON.stringify(["env", "project", thread, HOST])}`;
/** What this tab hears when another one saves T3's drafts. */
const savedInAnotherTab = (modes: Readonly<Record<string, RuntimeMode>>) =>
  window.dispatchEvent(
    new StorageEvent("storage", {
      key: COMPOSER_DRAFT_STORAGE_KEY,
      newValue: JSON.stringify({
        state: {
          draftsByThreadKey: Object.fromEntries(
            Object.entries(modes).map(([key, runtimeMode]) => [key, { runtimeMode }]),
          ),
        },
      }),
    }),
  );

interface Shown {
  readonly instance: string | null;
  readonly environment: string;
  readonly project: string | null;
  readonly threadProject: string | null;
  readonly thread: string;
  readonly model: string;
  readonly multipleModels: boolean;
  readonly messages?: ReadonlyArray<{ readonly id: string; readonly text: string }>;
  /** A fork of another thread, in this mode on the server. */
  readonly forkIn?: RuntimeMode;
}

async function open(first: Partial<Shown> = {}, tag?: unknown, hostMode = "supervised") {
  await using stack = new AsyncDisposableStack();
  stack.defer(() => sessionStorage.clear());
  const picker = stack.use(
    installPicker({
      environment: "env",
      projects: [
        { id: "project", sleeping: false, instances: [BOXA] },
        { id: "second", sleeping: false, instances: [BOXA] },
      ],
    }),
  );
  if (tag !== null) stack.use(installLabTag(tag ?? labSettings(picker.origin, hostMode)));
  threads += 1;
  let shown: Shown = {
    instance: HOST,
    environment: "env",
    project: "project",
    threadProject: "project",
    thread: `scope-${threads}`,
    model: "opus",
    multipleModels: false,
    ...first,
  };
  let boxa!: BoxaSend;
  let providers!: ReadonlyArray<ServerProvider>;
  const errors: Array<string | null> = [];
  // T3's own handler, as far as the module relies on it.
  const native = vi.fn((mode: RuntimeMode) =>
    drafts().setRuntimeMode(DraftId.make(shown.thread), mode),
  );
  const composerRef = {
    current: {
      focusAtEnd: () => {},
      getSendContext: () => ({
        selectedModelSelection: { instanceId: shown.instance, model: shown.model },
      }),
    },
  };
  function Probe(props: Shown) {
    const provider = {
      instanceId: props.instance,
      driver: "claudeAgent",
      enabled: true,
    } as unknown as ServerProvider;
    providers = useBoxaProviders(
      [provider],
      props.environment,
      props.project,
      props.multipleModels,
    );
    const draftTarget = DraftId.make(props.thread);
    const draftMode = useComposerDraftStore(
      (store) => store.getComposerDraft(draftTarget)?.runtimeMode ?? null,
    );
    boxa = useBoxaSend({
      environmentId: props.environment as EnvironmentId,
      threadKey: props.thread,
      draftTarget,
      thread: {
        id: props.thread as ThreadId,
        projectId: props.threadProject,
        runtimeMode: props.forkIn ?? SUPERVISED,
        lineage: { parentThreadId: props.forkIn ? "parent" : null },
      },
      messages: props.messages,
      projectId: props.project,
      provider: props.instance === null ? null : provider,
      multipleModels: props.multipleModels,
      draftMode,
      runtimeMode: draftMode ?? "full-access",
      composerRef: composerRef as never,
      reportError: (message) => errors.push(message),
    });
    return null;
  }
  let screen = await render(<Probe {...shown} />, { router: false });
  stack.defer(() => screen[Symbol.asyncDispose]());
  await drainMessages();
  const owned = stack.move();
  return {
    [Symbol.asyncDispose]: () => owned.disposeAsync(),
    picker,
    errors,
    native,
    boxa: () => boxa,
    mode: () => boxa.runtimeMode,
    offered: () => providers[0]!.supportedRuntimeModes,
    choose: (mode: RuntimeMode) => boxa.modeChange(native)(mode),
    show: async (next: Partial<Shown>) => {
      shown = { ...shown, ...next };
      await screen.rerender(<Probe {...shown} />);
    },
    remount: async () => {
      await screen.unmount();
      screen = await render(<Probe {...shown} />, { router: false });
    },
    send: (detached = false) =>
      boxa.beforeSend({
        selection: { instanceId: shown.instance ?? BOXA, model: shown.model } as never,
        detached,
      }),
  };
}

it("leaves everything to T3 without the tag", async () => {
  await using lab = await open({ instance: BOXA }, null);
  expect(lab.mode()).toBe("full-access");
  expect(lab.offered()).toBeUndefined();
  expect(lab.send()).toBeNull();
  lab.choose("auto");
  expect(lab.native).toHaveBeenCalledExactlyOnceWith("auto");
  expect(lab.picker.requests).toEqual([]);
});

it("stops a Boxa but not a Supervised HOST when the Lab names no picker", async () => {
  await using lab = await open({ instance: BOXA }, { send: {} });
  expect(lab.mode()).toBe(SUPERVISED);
  expect(await lab.send()).toBe(false);
  expect(lab.errors).toEqual([expect.stringContaining("nespojilo se službou")]);
  await lab.show({ instance: HOST });
  expect(lab.send()).toBeNull();
});

it("leaves an agent the Lab did not make to T3", async () => {
  await using lab = await open({ instance: "opencode" });
  expect(lab.mode()).toBe("full-access");
  expect(lab.offered()).toBeUndefined();
  expect(lab.send()).toBeNull();
  lab.choose("auto-accept-edits");
  expect(lab.native).toHaveBeenCalledOnce();
  await vi.waitFor(() => expect(lab.mode()).toBe("auto-accept-edits"));
});

it("sends several models Supervised and wakes nothing", async () => {
  await using lab = await open({ instance: BOXA, multipleModels: true });
  expect(lab.mode()).toBe(SUPERVISED);
  expect(lab.offered()).toEqual([SUPERVISED]);
  expect(lab.send()).toBeNull();
  lab.choose("full-access");
  expect(lab.mode()).toBe(SUPERVISED);
  expect(lab.native).not.toHaveBeenCalled();
  expect(lab.picker.wakes()).toEqual([]);
});

it.each([
  ["no Project", { project: null, threadProject: null }],
  ["another Project than its thread", { threadProject: "elsewhere" }],
  ["no provider yet", { instance: null }],
] as const)("refuses a Boxa with %s", async (_name, scope) => {
  await using lab = await open({ instance: BOXA, ...scope });
  expect(await lab.send()).toBe(false);
  expect(lab.errors).toHaveLength(1);
  expect(lab.picker.wakes()).toEqual([]);
});

it("refuses a detached send, whose text T3 has already put into the draft", async () => {
  await using lab = await open({ instance: BOXA });
  expect(await lab.send(true)).toBe(false);
  expect(lab.picker.wakes()).toEqual([]);
});

describe("Auto on HOST", () => {
  it("holds across turns and remounts, without asking the picker", async () => {
    await using lab = await open();
    expect(lab.mode()).toBe(SUPERVISED);
    lab.choose("auto");
    await lab.remount();
    expect(lab.mode()).toBe("auto");
    // Neither T3's draft nor the tab knows about it, so a new page starts Supervised again.
    expect(draftOf(`scope-${threads}`)).toBeNull();
    expect(sessionStorage).toHaveLength(0);
    const asked = lab.picker.requests.length;
    expect(lab.send()).toBeNull();
    expect(lab.send()).toBeNull();
    expect(lab.picker.requests.slice(asked).map(({ url }) => url)).not.toContain("/wake");
  });

  it.each([
    ["agent", { instance: "codex-host" }],
    ["Project", { project: "second", threadProject: "second" }],
    ["environment", { environment: "env-2" }],
    ["thread", { thread: "another-thread" }],
    ["number of models", { multipleModels: true }],
  ] as const)("does not follow the user to another %s", async (what, next) => {
    await using lab = await open();
    const back = { instance: HOST, project: "project", threadProject: "project" };
    const thread = `scope-${threads}`;
    lab.choose("auto");
    await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
    await lab.show(next);
    expect(lab.mode()).toBe(SUPERVISED);
    await lab.show({ ...back, environment: "env", thread, multipleModels: false });
    // Another thread has its own choice. Everything else ends the grant for good.
    expect(lab.mode()).toBe(what === "thread" ? "auto" : SUPERVISED);
  });

  it("is never taken from a mode HOST may not use", async () => {
    await using lab = await open();
    lab.choose("full-access");
    lab.choose("auto-accept-edits");
    expect(lab.mode()).toBe(SUPERVISED);
    expect(lab.native).not.toHaveBeenCalled();
  });
});

describe("a lower choice", () => {
  it("lives in T3's draft for a Boxa and follows the thread, never upwards", async () => {
    await using lab = await open({ instance: BOXA });
    const thread = `scope-${threads}`;
    await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
    lab.choose("auto");
    await lab.remount();
    expect(lab.mode()).toBe("auto");
    expect(draftOf(thread)?.runtimeMode).toBe("auto");
    expect(sessionStorage).toHaveLength(0);
    await lab.show({ project: "second", threadProject: "second" });
    expect(lab.mode()).toBe("auto");
    // Auto of a Boxa is no Auto on HOST, where the Lab starts Supervised.
    await lab.show({ project: "project", threadProject: "project", instance: HOST });
    expect(lab.mode()).toBe(SUPERVISED);
    await lab.show({ instance: BOXA });
    lab.choose("full-access");
    await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  });

  it("on HOST stays in the draft and in the compiled Lab's key until the user picks Auto", async () => {
    await using lab = await open({}, undefined, "auto");
    const thread = `scope-${threads}`;
    await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
    expect(draftOf(thread)).toBeNull();
    lab.choose(SUPERVISED);
    await lab.remount();
    expect(lab.mode()).toBe(SUPERVISED);
    expect(draftOf(thread)?.runtimeMode).toBe(SUPERVISED);
    expect(sessionStorage.getItem(compiledLabKey(thread))).toBe("1");
    lab.choose("auto");
    await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
    expect(draftOf(thread)?.runtimeMode).toBe("auto");
    expect(sessionStorage).toHaveLength(0);
  });

  it("read from the draft on HOST gets the compiled Lab's key too, for this tab after a switch", async () => {
    drafts().setRuntimeMode(DraftId.make(`scope-${threads + 1}`), SUPERVISED);
    await using lab = await open({}, undefined, "auto");
    expect(lab.mode()).toBe(SUPERVISED);
    expect(sessionStorage.getItem(compiledLabKey(`scope-${threads}`))).toBe("1");
  });

  it("made on HOST in the compiled Lab goes from its key into the draft", async () => {
    sessionStorage.setItem(compiledLabKey(`scope-${threads + 1}`), "1");
    await using lab = await open({}, undefined, "auto");
    expect(lab.mode()).toBe(SUPERVISED);
    expect(draftOf(`scope-${threads}`)?.runtimeMode).toBe(SUPERVISED);
  });

  it("made in another tab counts at once, without replacing the draft of that tab", async () => {
    await using lab = await open({ instance: BOXA });
    const thread = `scope-${threads}`;
    const target = DraftId.make(thread);
    await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
    savedInAnotherTab({ [thread]: SUPERVISED });
    await vi.waitFor(() => expect(lab.mode()).toBe(SUPERVISED));
    expect(draftOf(thread)).toBeNull();
    // With text of its own this tab saves the whole draft, and the choice has to be in it.
    drafts().setPrompt(target, "typed here");
    await vi.waitFor(() => expect(draftOf(thread)?.runtimeMode).toBe(SUPERVISED));
    savedInAnotherTab({ [thread]: "full-access" });
    await lab.remount();
    expect(lab.mode()).toBe(SUPERVISED);
    lab.choose("full-access");
    await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  });
});

it("keeps a side chat or a fork of a Boxa in its mode until the user picks one there", async () => {
  await using lab = await open({ instance: BOXA, forkIn: SUPERVISED });
  await vi.waitFor(() => expect(lab.offered()).toContain("full-access"));
  expect(lab.mode()).toBe(SUPERVISED);
  expect(draftOf(`scope-${threads}`)).toBeNull();
  lab.choose("full-access");
  await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
});

it("keeps a side chat or a fork on HOST in its mode until the user picks one there", async () => {
  await using lab = await open({ forkIn: "auto" }, undefined, "auto");
  await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
  await lab.show({ thread: "supervised-fork", forkIn: SUPERVISED });
  expect(lab.mode()).toBe(SUPERVISED);
  lab.choose("auto");
  await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
});

it("shows a lower mode only once the queued messages have it too", async () => {
  let mode = "full-access";
  let answer = Promise.withResolvers<void>();
  const projectId = "project";
  const thread = { projectId, modelSelection: { instanceId: BOXA, model: "opus" } };
  const unused = { label: "unused" };
  guardThreadCommands(
    {
      startTurn: unused,
      resumeThreadQueue: unused,
      promoteQueuedRun: unused,
      editQueuedRun: unused,
      respondToUserInput: unused,
      resolveGuestMessage: unused,
      retryWorkspacePreparation: unused,
      setRuntimeMode: {
        label: "mode",
        run: (_registry: unknown, target: { readonly input: { readonly runtimeMode: string } }) =>
          Effect.tryPromise({
            try: async () => {
              await answer.promise;
              mode = target.input.runtimeMode;
              return { sequence: 1 };
            },
            catch: () => "active turn",
          }),
      },
    } as never,
    AtomRegistry.make(),
    {
      shell: () => ({ ...thread, runtimeMode: mode }),
      sequence: () => 1,
      projection: () => ({
        thread: { ...thread, runtimeMode: mode },
        runs: [
          { id: "active", status: "running" },
          { id: "queued", status: "queued" },
        ],
        attempts: [],
        messages: [],
      }),
    } as never,
  );
  await using lab = await open({ instance: BOXA });
  const first = `scope-${threads}`;
  await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  lab.choose("auto");
  await drainMessages();
  expect(lab.mode()).toBe("full-access");
  answer.reject(new Error("has an active turn"));
  await vi.waitFor(() => expect(lab.errors.at(-1)).toMatch(/začala i zpráva ve frontě/));
  expect(lab.mode()).toBe("full-access");

  answer = Promise.withResolvers<void>();
  lab.choose("auto");
  answer.resolve();
  await vi.waitFor(() => expect(lab.mode()).toBe("auto"));
  expect(lab.errors.at(-1)).toBeNull();
  expect(mode).toBe("auto");

  // The user leaves before the server has answered.
  answer = Promise.withResolvers<void>();
  lab.choose(SUPERVISED);
  await lab.show({ thread: `${first}-next` });
  answer.resolve();
  await vi.waitFor(() => expect(draftOf(first)?.runtimeMode).toBe(SUPERVISED));
  expect(draftOf(`${first}-next`)).toBeNull();
});

it("drops a send held for an image when the user picks another mode", async () => {
  await using lab = await open();
  const target = `scope-${threads}`;
  const image = { id: "image", name: "a.png", file: new File([], "a.png"), hidden: false };
  addPreparingComposerImages(target, [image]);
  const held = holdComposerSend(DraftId.make(target));
  lab.choose("auto");
  expect(await held).toEqual({ status: "cancelled" });
  cancelPreparingComposerImages(target);
});

it.each([
  ["Project", { project: "second", threadProject: "second" }],
  ["model", { model: "sonnet" }],
  ["agent", { instance: HOST }],
  ["number of models", { multipleModels: true }],
  ["thread", { thread: "left-for" }],
] as const)("drops a ready Boxa after a change of the %s", async (_name, next) => {
  await using lab = await open({ instance: BOXA });
  await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  const wake = lab.picker.holdWakes();
  const result = lab.send();
  await vi.waitFor(() => expect(lab.picker.wakes()).toHaveLength(1));
  await lab.show(next);
  wake.finish();
  expect(await result).toBe(false);
  expect(lab.errors).toHaveLength(1);
});

describe("the last look before a message leaves", () => {
  it("refuses once another mode is on screen, also after leaving the thread", async () => {
    await using lab = await open({ instance: BOXA });
    await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
    const sent = lab.boxa();
    const uploads = Promise.withResolvers<void>();
    const waiting = sent.recheckMode(uploads.promise);
    lab.choose(SUPERVISED);
    await vi.waitFor(() => expect(lab.mode()).toBe(SUPERVISED));
    uploads.reject(new Error("T3 reports this one"));
    expect(await waiting).toMatchObject({ _tag: "Failure" });
    expect(sent.requireSameMode).toThrow("Oprávnění se změnila");
    const next = lab.boxa();
    expect(await next.recheckMode(Promise.resolve())).toBeNull();
    await lab.show({ thread: "elsewhere" });
    expect(sent.requireSameMode).toThrow("Oprávnění se změnila");
    expect(next.requireSameMode).not.toThrow();
  });
});

it.each([
  ["all of it", "do this", "do this", ""],
  ["the part before an addition", "do this", "do this and that", "and that"],
  ["nothing of another text", "1", "100 reasons", "100 reasons"],
  ["nothing of an edited text", "do this", "please do this", "please do this"],
])("takes %s out of the draft after its delivery", async (_name, sent, draft, left) => {
  await using lab = await open();
  const thread = `scope-${threads}`;
  drafts().setPrompt(DraftId.make(thread), draft);
  const shown = vi.fn();
  const reason = { requestId: "request", sent, prompt: sent, showPrompt: shown };
  expect(lab.boxa().clearDelivered({ ...reason, acknowledged: true })).toBe(true);
  expect(draftOf(thread)?.prompt ?? "").toBe(left);
  expect(shown.mock.calls).toEqual(left === draft ? [] : [[left]]);
});

it("keeps a text whose delivery is unknown until the thread shows it as the reason", async () => {
  await using lab = await open();
  const thread = `scope-${threads}`;
  drafts().setPrompt(DraftId.make(thread), "do this ");
  const shown = vi.fn();
  const reason = { requestId: "one", sent: "do this ", prompt: "do this ", showPrompt: shown };
  expect(lab.boxa().clearDelivered({ ...reason, acknowledged: false })).toBe(true);
  await lab.show({
    messages: [
      { id: "approval-feedback:another", text: "do this" },
      { id: "approval-feedback:one", text: "from another tab" },
      { id: "message", text: "do this" },
    ],
  });
  expect(draftOf(thread)?.prompt).toBe("do this ");
  await lab.show({ thread: "elsewhere", messages: [] });
  await lab.show({ thread, messages: [{ id: "approval-feedback:one", text: "do this" }] });
  expect(draftOf(thread)?.prompt ?? "").toBe("");
  expect(shown.mock.calls).toEqual([[""]]);
  // Written again on purpose, the same words stay.
  drafts().setPrompt(DraftId.make(thread), "do this ");
  await lab.show({ messages: [{ id: "approval-feedback:one", text: "do this" }] });
  expect(draftOf(thread)?.prompt).toBe("do this ");
});
