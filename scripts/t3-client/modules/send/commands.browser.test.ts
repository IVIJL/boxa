// oxlint-disable t3code/no-mock-soup-in-tests -- Only the frame is fake. It runs the Lab's own bridge.js.
// Every command that can start an agent without the composer, against a server double that keeps only
// the mode of the thread.
import { runAtomCommand, squashAtomCommandFailure } from "@t3tools/client-runtime/state/runtime";
import * as Effect from "effect/Effect";
import * as AtomRegistry from "effect/reactivity/AtomRegistry";
import { expect, it, vi } from "vite-plus/test";

import {
  guardComposerTurn,
  guardThreadCommands,
  lowerQueue,
  showMode,
  type ThreadReaders,
  wouldQueueRunHigher,
} from "./commands";
import { installLabTag, installPicker, labSettings } from "./testing/picker";

vi.mock("./frame", () => import("./testing/picker"));

type Commands = Parameters<typeof guardThreadCommands>[0];
type Mode = "approval-required" | "auto" | "full-access";
const BOXA = { instanceId: "claudeAgent-p0123456789abcdef0123", model: "sonnet" };
const CODEX = { instanceId: "codex-p0123456789abcdef0123", model: "astra" };
const HOST = { instanceId: "claudeAgent-host", model: "sonnet" };
const OTHER = { instanceId: "opencode", model: "any" };
const wakeOf = ({ instanceId: instance, model }: typeof BOXA) => ({
  environment: "env",
  project: "project",
  instance,
  model,
});

let lastThread = 0;
/** One thread, the server's commands on it and the Lab around them. */
function openThread(input: {
  readonly on?: typeof BOXA;
  readonly server: Mode;
  readonly shown?: Mode;
  /** The mode a turn is running in. */
  readonly running?: Mode;
  readonly queue?: ReadonlyArray<typeof BOXA>;
  readonly question?: "live" | "message";
  /** Like Claude, the server takes no other mode while a turn runs. */
  keepsMode?: boolean;
  readonly lab?: boolean;
}) {
  using stack = new DisposableStack();
  const picker = stack.use(
    installPicker({
      environment: "env",
      projects: [{ id: "project", sleeping: true, instances: [BOXA.instanceId] }],
    }),
  );
  if (input.lab !== false) stack.use(installLabTag(labSettings(picker.origin)));
  const registry = AtomRegistry.make();
  stack.defer(() => registry.dispose());
  // The module remembers what it set for a thread, so each test has its own.
  const threadId = `thread-${++lastThread}`;
  const ref = { environmentId: "env", threadId } as never;
  const thread = {
    projectId: "project",
    modelSelection: input.on ?? BOXA,
    runtimeMode: input.server as string,
  };
  /** The last change the server made, and the last one the client's copy of the thread has. */
  const sequence = { server: 1, copy: 1 };
  const attempts = [{ id: "attempt", startedModes: { runtimeMode: input.running } }];
  const runs = [
    ...(input.running
      ? [{ id: "active", status: "running", activeAttemptId: "attempt", userMessageId: "m" }]
      : []),
    ...(input.queue ?? []).map((modelSelection, index) => ({
      id: `queued-${index}`,
      status: "queued",
      userMessageId: `queued-${index}`,
      modelSelection,
    })),
  ];
  const runtimeRequests = [
    { id: "question", responseCapability: { type: input.question ?? "live" } },
  ];
  const readers = {
    shell: () => thread,
    sequence: () => sequence.copy,
    projection: () => ({ thread, runs, attempts, messages: [], runtimeRequests }),
  } as unknown as ThreadReaders;

  const reached: Array<string> = [];
  const command = (label: string) => ({
    label,
    run: (_registry: unknown, target: { readonly input: Record<string, unknown> }) =>
      Effect.suspend(() => {
        if (label === "setRuntimeMode") {
          if (input.keepsMode) return Effect.fail("active turn");
          thread.runtimeMode = target.input.runtimeMode as string;
          sequence.copy = ++sequence.server;
          reached.push(`mode ${thread.runtimeMode}`);
        } else reached.push(label);
        return Effect.succeed({ sequence: sequence.server });
      }),
  });
  const names = [
    "setRuntimeMode",
    "startTurn",
    "resumeThreadQueue",
    "promoteQueuedRun",
    "editQueuedRun",
    "respondToUserInput",
    "respondToApproval",
    "resolveGuestMessage",
    "retryWorkspacePreparation",
  ] as const;
  const native = Object.fromEntries(names.map((name) => [name, command(name)]));
  const commands = guardThreadCommands(native as never, registry, readers);
  const composerTurn = guardComposerTurn(native.startTurn as never);
  if (input.shown) stack.defer(showMode(ref, input.shown));

  const run = async (name: (typeof names)[number] | "composerTurn", more: object = {}) => {
    const chosen = name === "composerTurn" ? composerTurn : commands[name as keyof Commands];
    const result = await runAtomCommand(
      registry,
      chosen as never,
      { environmentId: "env", input: { threadId, ...more } } as never,
      { reportFailure: false },
    );
    if (result._tag === "Success") return "done";
    return (squashAtomCommandFailure(result) as Error).message;
  };
  /** The client's copy goes back to what it was before the last change. */
  const lagBehind = (mode: Mode) => {
    thread.runtimeMode = mode;
    sequence.copy = sequence.server - 1;
  };
  /** Another tab sets the mode, and the client's copy has it at once. */
  const setElsewhere = (mode: Mode) => {
    thread.runtimeMode = mode;
    sequence.copy = ++sequence.server;
  };
  const owned = stack.move();
  return {
    ref,
    thread,
    picker,
    reached,
    run,
    lagBehind,
    setElsewhere,
    [Symbol.dispose]: () => owned.dispose(),
  };
}

const STARTS = [
  ["Resume", "startTurn", { runtimeMode: "full-access", dispatchMode: "start" }],
  ["a held queue", "resumeThreadQueue", {}],
  ["a guest's message", "resolveGuestMessage", { decision: "send" }],
  ["a second try to prepare the worktree", "retryWorkspacePreparation", {}],
  ["an answer that starts a turn", "respondToUserInput", { requestId: "question" }],
] as const;

it.each(STARTS)("wakes the Boxa before %s, or keeps it back", async (_name, command, input) => {
  using lab = openThread({ server: "full-access", shown: "full-access", question: "message" });
  lab.picker.answerWakes({ error: "Boxa did not start." });
  expect(await lab.run(command, input)).toBe("Boxa did not start.");
  expect(lab.reached).toEqual([]);
  lab.picker.answerWakes({ ready: true });
  expect(await lab.run(command, input)).toBe("done");
  expect(lab.reached).toEqual([command]);
  expect(lab.picker.wakes()).toEqual([wakeOf(BOXA), wakeOf(BOXA)]);
});

it.each(STARTS.slice(1))("runs %s in the mode on screen", async (_name, command, input) => {
  using lab = openThread({
    server: "full-access",
    shown: "approval-required",
    question: "message",
  });
  expect(await lab.run(command, input)).toBe("done");
  expect(lab.reached).toEqual(["mode approval-required", command]);
});

it.each(STARTS.slice(1))(
  "keeps %s back while the server keeps more",
  async (_name, command, input) => {
    using lab = openThread({
      server: "full-access",
      shown: "approval-required",
      running: "full-access",
      question: "message",
      keepsMode: true,
    });
    expect(await lab.run(command, input)).toMatch(/Běžící úloha má vyšší/);
    expect(lab.reached).toEqual([]);
  },
);

it("leaves the rest to T3", async () => {
  using lab = openThread({ server: "full-access", shown: "approval-required" });
  for (const [command, input] of [
    ["respondToApproval", {}],
    ["respondToUserInput", { requestId: "question" }],
    ["resolveGuestMessage", { decision: "dismiss" }],
    ["editQueuedRun", { runId: "queued-0" }],
  ] as const) {
    expect(await lab.run(command, input)).toBe("done");
  }
  expect(lab.picker.requests).toEqual([]);
});

it.each([
  ["another agent", { on: OTHER }],
  ["a page without the Lab's tag", { lab: false }],
])("changes nothing for %s", async (_name, more) => {
  using t3 = openThread({
    server: "full-access",
    shown: "approval-required",
    running: "full-access",
    question: "message",
    ...more,
  });
  for (const [, command, input] of STARTS) expect(await t3.run(command, input)).toBe("done");
  expect(await t3.run("promoteQueuedRun")).toBe("done");
  expect(await t3.run("composerTurn", { runtimeMode: "approval-required" })).toBe("done");
  expect(t3.reached).toEqual([
    ...STARTS.map(([, command]) => command),
    "promoteQueuedRun",
    "startTurn",
  ]);
  expect(t3.picker.requests).toEqual([]);
});

it("starts the Boxa of each agent in the queue, or only of the message sent now", async () => {
  using lab = openThread({ server: "auto", shown: "auto", queue: [BOXA, CODEX, BOXA, HOST] });
  await lab.run("resumeThreadQueue");
  expect(lab.picker.wakes()).toEqual([wakeOf(BOXA), wakeOf(CODEX)]);
  await lab.run("resumeThreadQueue", { runId: "queued-1" });
  expect(lab.picker.wakes().slice(2)).toEqual([wakeOf(CODEX)]);
  await lab.run("resumeThreadQueue", { runId: "queued-3" });
  expect(lab.picker.wakes()).toHaveLength(3);
});

it("reads the mode on screen after the Boxa has started", async () => {
  using lab = openThread({ server: "full-access" });
  const wake = lab.picker.holdWakes();
  const leave = showMode(lab.ref, "full-access");
  const queue = lab.run("resumeThreadQueue");
  const turn = lab.run("startTurn", { runtimeMode: "full-access" });
  await vi.waitFor(() => expect(lab.picker.wakes()).toHaveLength(2));
  leave();
  using _shown = { [Symbol.dispose]: showMode(lab.ref, "approval-required") };
  wake.finish();
  expect(await queue).toBe("done");
  expect(await turn).toMatch(/Oprávnění se změnila/);
  expect(lab.reached).toEqual(["mode approval-required", "resumeThreadQueue"]);
});

it("starts new threads of a side chat or of several models in their own Boxa and mode", async () => {
  using lab = openThread({ server: "approval-required" });
  const createThread = { projectId: "project", modelSelection: CODEX };
  const input = { runtimeMode: "approval-required", modelSelection: CODEX };
  expect(await lab.run("startTurn", { ...input, bootstrap: { createThread } })).toBe("done");
  expect(await lab.run("startTurn", input)).toBe("done");
  expect(lab.picker.wakes()).toEqual([wakeOf(CODEX), wakeOf(CODEX)]);
  const homeless = { createThread: { ...createThread, projectId: null } };
  expect(await lab.run("startTurn", { ...input, bootstrap: homeless })).toMatch(
    /nesouhlasí s vybranou Boxou/,
  );
  expect(lab.reached).toEqual(["startTurn", "startTurn"]);
});

it("sends nothing into a turn that runs higher than the screen says", async () => {
  using lab = openThread({
    server: "approval-required",
    shown: "approval-required",
    running: "full-access",
    question: "message",
  });
  const steer = { runtimeMode: "approval-required" };
  expect(await lab.run("promoteQueuedRun")).toMatch(/vyšší oprávnění/);
  expect(await lab.run("respondToUserInput", { requestId: "question" })).toMatch(/vyšší oprávnění/);
  expect(await lab.run("composerTurn", steer)).toMatch(/vyšší oprávnění/);
  expect(await lab.run("composerTurn", { ...steer, dispatchMode: "steer" })).toMatch(
    /vyšší oprávnění/,
  );
  expect(lab.reached).toEqual([]);
  expect(await lab.run("composerTurn", { ...steer, dispatchMode: "queue" })).toBe("done");
  expect(await lab.run("composerTurn", { ...steer, dispatchMode: "restart" })).toBe("done");
  using same = openThread({ server: "auto", shown: "full-access", running: "auto" });
  expect(await same.run("promoteQueuedRun")).toBe("done");
  expect(await same.run("composerTurn", { runtimeMode: "full-access" })).toBe("done");
});

it("lowers waiting messages with the screen, or says that they stay as they are", async () => {
  using idle = openThread({ server: "full-access" });
  expect(wouldQueueRunHigher(idle.ref, "approval-required")).toBe(false);
  using lab = openThread({ server: "full-access", queue: [BOXA] });
  expect(wouldQueueRunHigher(lab.ref, "full-access")).toBe(false);
  expect(wouldQueueRunHigher(lab.ref, "approval-required")).toBe(true);
  await lowerQueue(lab.ref, "approval-required");
  expect(lab.reached).toEqual(["mode approval-required"]);
  // The client's own copy of the thread learns it later.
  lab.lagBehind("full-access");
  expect(wouldQueueRunHigher(lab.ref, "approval-required")).toBe(false);
  using busy = openThread({
    server: "full-access",
    running: "full-access",
    queue: [BOXA],
    keepsMode: true,
  });
  await expect(lowerQueue(busy.ref, "auto")).rejects.toThrow(/začala i zpráva ve frontě/);
});

it("lowers a mode that another tab raised right after this page set it", async () => {
  using lab = openThread({ server: "full-access", shown: "approval-required", queue: [BOXA] });
  expect(await lab.run("setRuntimeMode", { runtimeMode: "approval-required" })).toBe("done");
  lab.setElsewhere("full-access");
  expect(wouldQueueRunHigher(lab.ref, "approval-required")).toBe(true);
  expect(await lab.run("resumeThreadQueue", { runId: "queued-0" })).toBe("done");
  lab.setElsewhere("full-access");
  expect(await lab.run("resumeThreadQueue", { runId: "queued-0" })).toBe("done");
  const lowered = ["mode approval-required", "resumeThreadQueue"];
  expect(lab.reached).toEqual(["mode approval-required", ...lowered, ...lowered]);
});

it("goes by the mode it set while its own copy of the thread lags behind", async () => {
  const claude: Parameters<typeof openThread>[0] = {
    server: "full-access",
    shown: "approval-required",
    queue: [BOXA],
  };
  using lowered = openThread(claude);
  expect(await lowered.run("setRuntimeMode", { runtimeMode: "approval-required" })).toBe("done");
  // Resume lowers the mode, starts the turn and releases the queue. Claude's turn already runs then,
  // so the server would refuse to set even the same mode again.
  lowered.lagBehind("full-access");
  claude.keepsMode = true;
  expect(await lowered.run("resumeThreadQueue")).toBe("done");
  expect(lowered.reached).toEqual(["mode approval-required", "resumeThreadQueue"]);
  using raised = openThread({ server: "approval-required", queue: [BOXA] });
  expect(await raised.run("setRuntimeMode", { runtimeMode: "full-access" })).toBe("done");
  raised.lagBehind("approval-required");
  expect(wouldQueueRunHigher(raised.ref, "approval-required")).toBe(true);
});

it("never lets HOST run above Auto", async () => {
  using lab = openThread({ on: HOST, server: "full-access", shown: "auto" });
  expect(await lab.run("startTurn", { runtimeMode: "full-access" })).toMatch(
    /Oprávnění se změnila/,
  );
  expect(await lab.run("resumeThreadQueue")).toBe("done");
  expect(lab.reached).toEqual(["mode auto", "resumeThreadQueue"]);
  expect(lab.picker.requests).toEqual([]);
  using unseen = openThread({ on: HOST, server: "full-access" });
  expect(await unseen.run("startTurn", { runtimeMode: "full-access" })).toMatch(
    /nejvýš v režimu Auto/,
  );
  using mixed = openThread({ server: "auto", shown: "full-access", queue: [HOST] });
  expect(await mixed.run("setRuntimeMode", { runtimeMode: "full-access" })).toMatch(
    /zpráva pro HOST/,
  );
  expect(mixed.reached).toEqual([]);
  expect(await mixed.run("setRuntimeMode", { runtimeMode: "approval-required" })).toBe("done");
  using edited = openThread({ server: "full-access", shown: "full-access", queue: [BOXA] });
  expect(await edited.run("editQueuedRun", { modelSelection: HOST })).toBe("done");
  expect(edited.reached).toEqual(["mode auto", "editQueuedRun"]);
});
