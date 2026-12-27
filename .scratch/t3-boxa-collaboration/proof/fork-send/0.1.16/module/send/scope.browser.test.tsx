// oxlint-disable t3code/no-mock-soup-in-tests -- Only the frame is fake. It runs the Lab's own bridge.js.
// What the hooks decide for each scope. Whole sends are in send.browser.test.tsx.
import { describe, expect, it, vi } from "vite-plus/test";

import {
  addPreparingComposerImages,
  cancelPreparingComposerImages,
  holdComposerSend,
} from "../../components/chat/preparingComposerImages";
import { DraftId } from "../../composerDraftStore";
import { render } from "../../../test/render";
import { type BoxaSend, useBoxaProviders, useBoxaSend } from "./index";
import type { RuntimeMode, ServerProvider } from "./t3";
import { drainMessages, installLabTag, installPicker, labSettings } from "./testing/picker";

vi.mock("./frame", () => import("./testing/picker"));

const BOXA = "claudeAgent-p0123456789abcdef0123";
const HOST = "claudeAgent-host";
const SUPERVISED = "approval-required";

let threads = 0;

interface Shown {
  readonly instance: string | null;
  readonly environment: string;
  readonly project: string | null;
  readonly threadProject: string | null;
  readonly thread: string;
  readonly model: string;
  readonly multipleModels: boolean;
}

async function open(first: Partial<Shown> = {}, tag?: unknown) {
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
  if (tag !== null) stack.use(installLabTag(tag ?? labSettings(picker.origin, "supervised")));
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
  const errors: string[] = [];
  const native = vi.fn<(mode: RuntimeMode) => void>();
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
    boxa = useBoxaSend({
      environmentId: props.environment,
      threadKey: props.thread,
      draftTarget: DraftId.make(props.thread),
      thread: { id: props.thread, projectId: props.threadProject },
      projectId: props.project,
      provider: props.instance === null ? null : provider,
      multipleModels: props.multipleModels,
      runtimeMode: "full-access",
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
  expect(lab.errors).toEqual([expect.stringContaining("picker is not available")]);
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

it("keeps a lower Boxa choice over a reload, but only in its scope", async () => {
  await using lab = await open({ instance: BOXA });
  await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  lab.choose("auto");
  await lab.remount();
  expect(lab.mode()).toBe("auto");
  expect(Object.values(sessionStorage)).toEqual(["auto"]);
  await lab.show({ project: "second", threadProject: "second" });
  expect(lab.mode()).toBe("full-access");
  await lab.show({ project: "project", threadProject: "project" });
  lab.choose("full-access");
  await vi.waitFor(() => expect(lab.mode()).toBe("full-access"));
  expect(sessionStorage).toHaveLength(0);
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
