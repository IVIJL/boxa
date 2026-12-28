// The check in front of T3's own commands, for every way to start the agent that goes around the
// composer: Resume, "Send now", an answer that starts a turn, a side chat, several models and so on.
// `state/threads.ts` imports this file, so it must not import T3 code that needs `state/threads.ts`.
import {
  type AtomCommand,
  isAtomCommandInterrupted,
  runAtomCommand,
  squashAtomCommandFailure,
} from "@t3tools/client-runtime/state/runtime";
import type { ThreadStructure } from "@t3tools/client-runtime/state/shell";
import { resolveActiveThreadRun } from "@t3tools/client-runtime/state/thread-workflows";
import type { createThreadEnvironmentAtoms } from "@t3tools/client-runtime/state/threads";
import type { ThreadId } from "@t3tools/contracts/baseSchemas";
import type { ScopedThreadRef } from "@t3tools/contracts/environment";
import type { ModelSelection } from "@t3tools/contracts/modelSelection";
import * as Effect from "effect/Effect";
import type * as AtomRegistry from "effect/reactivity/AtomRegistry";

import { type BoxaSendConfig, readBoxaSendConfig } from "./config";
import { pickerAt } from "./picker";
import { instanceKind, isLower, lowestOf } from "./policy";
import type { RuntimeMode } from "./t3";
import {
  HIGHER_ON_HOST,
  HIGHER_RUNNING,
  HIGHER_WITH_HOST_QUEUE,
  KEPT_WITH_QUEUE,
  MODE_CHANGED,
  NO_PROJECT,
  SERVER_KEEPS_MODE,
} from "./texts";

type Commands = ReturnType<typeof createThreadEnvironmentAtoms>;
type Projection = Pick<
  ThreadStructure,
  "thread" | "runs" | "attempts" | "messages" | "runtimeRequests"
>;

/** What the client knows of a thread now. Null for one it does not have. */
export interface ThreadReaders {
  readonly shell: (
    ref: ScopedThreadRef,
  ) => Pick<Projection["thread"], "projectId" | "modelSelection" | "runtimeMode"> | null;
  readonly projection: (ref: ScopedThreadRef) => Projection | null;
  /** The server's last change that `shell` has. */
  readonly sequence: (environmentId: ScopedThreadRef["environmentId"]) => number | undefined;
}

const HOST_CEILING: RuntimeMode = "auto";
const CATCH_UP_MS = 2_000;

let t3:
  | (ThreadReaders & {
      readonly registry: AtomRegistry.AtomRegistry;
      readonly setRuntimeMode: Commands["setRuntimeMode"];
    })
  | null = null;

const keyOf = ({ environmentId, threadId }: ScopedThreadRef) => `${environmentId}:${threadId}`;
/** The mode each composer on screen shows. */
const shownModes = new Map<string, { readonly mode: RuntimeMode }>();
interface Change {
  /** Its number at the server, which counts all changes in order. */
  readonly sequence: number;
}
/** What this page last set as the mode of a thread. Its own copy of the thread learns it a bit later. */
const lastSet = new Map<string, Change & { readonly mode: RuntimeMode; readonly at: number }>();

const rememberSet = (ref: ScopedThreadRef, mode: RuntimeMode, { sequence }: Change) =>
  lastSet.set(keyOf(ref), { mode, sequence, at: Date.now() });

/** A composer shows this mode for the thread until the returned function is called. */
export function showMode(ref: ScopedThreadRef, mode: RuntimeMode): () => void {
  const key = keyOf(ref);
  const entry = { mode };
  shownModes.set(key, entry);
  return () => {
    if (shownModes.get(key) === entry) shownModes.delete(key);
  };
}

const isLab = (selection: ModelSelection | undefined) =>
  selection !== undefined && instanceKind(selection.instanceId) !== "other";

/**
 * What this page set counts only until its copy of the thread has that change. From then on the copy
 * is newer, for example when another tab raised the mode. Lowering without need is no way out: the
 * server refuses even the same mode while a turn of Claude runs.
 */
function isHigherOnServer(ref: ScopedThreadRef, than: RuntimeMode): boolean {
  const set = lastSet.get(keyOf(ref));
  const isBehind =
    set !== undefined &&
    Date.now() - set.at < CATCH_UP_MS &&
    (t3?.sequence(ref.environmentId) ?? 0) < set.sequence;
  const mode = isBehind ? set.mode : t3?.shell(ref)?.runtimeMode;
  return mode !== undefined && isLower(than, mode);
}

const queuedRuns = (thread: Projection | null) =>
  thread?.runs.filter(({ status }) => status === "queued") ?? [];

/** The agent a queued message goes to, as the server decides it. */
function selectionOf(thread: Projection, run: Projection["runs"][number]): ModelSelection {
  const message = thread.messages.find(({ id }) => id === run.userMessageId);
  return message?.followsThreadSelection ? thread.thread.modelSelection : run.modelSelection;
}

const hasHostQueue = (thread: Projection | null) =>
  thread !== null &&
  queuedRuns(thread).some((run) => instanceKind(selectionOf(thread, run).instanceId) === "host");

/** The mode of the running turn, which a message sent into it gets whatever the thread is set to. */
function runningMode(thread: Projection | null): RuntimeMode | null {
  const run = thread && resolveActiveThreadRun(thread);
  const attempt = run && thread.attempts.find(({ id }) => id === run.activeAttemptId);
  return run ? (attempt?.startedModes?.runtimeMode ?? thread.thread.runtimeMode) : null;
}

/** The server starts a queued message in the thread's mode, so that is what has to come down. */
async function lowerOnServer(ref: ScopedThreadRef, mode: RuntimeMode, refused: string) {
  if (t3 === null || !isHigherOnServer(ref, mode)) return;
  const result = await runAtomCommand(
    t3.registry,
    t3.setRuntimeMode,
    {
      environmentId: ref.environmentId,
      input: { threadId: ref.threadId, runtimeMode: mode, createdAt: new Date().toISOString() },
    },
    { reportFailure: false },
  );
  if (result._tag === "Success") {
    rememberSet(ref, mode, result.value);
    return;
  }
  // T3 refuses this for an agent that cannot change its mode during a turn.
  const thread = t3.projection(ref);
  const busy = thread !== null && resolveActiveThreadRun(thread) !== null;
  if (busy && !isAtomCommandInterrupted(result)) throw new Error(refused);
  throw squashAtomCommandFailure(result);
}

/** Whether a message waits in the thread that would start in a higher mode than this one. */
export const wouldQueueRunHigher = (ref: ScopedThreadRef, mode: RuntimeMode): boolean =>
  isHigherOnServer(ref, mode) && queuedRuns(t3?.projection(ref) ?? null).length > 0;

/** Gives the queued messages the lower mode. Throws the reason when they would keep the higher one. */
export const lowerQueue = (ref: ScopedThreadRef, mode: RuntimeMode): Promise<void> =>
  lowerOnServer(ref, mode, KEPT_WITH_QUEUE);

interface Start {
  readonly ref: ScopedThreadRef;
  readonly project: string | null | undefined;
  /** The agents that will run. */
  readonly selections: ReadonlyArray<ModelSelection>;
  /** The mode sent along. Without one the thread's own mode applies. */
  readonly mode?: RuntimeMode | undefined;
  /** It goes into the running turn if there is one. */
  readonly mayJoinTurn?: boolean;
}

/** Starts the Boxa of every agent and brings the mode down to the one on screen. */
async function prepare(config: BoxaSendConfig, start: Start): Promise<void> {
  const { ref, mode } = start;
  const targets = new Map(
    start.selections
      .filter(({ instanceId }) => instanceKind(instanceId) === "boxa")
      .map(({ instanceId, model }) => [JSON.stringify([instanceId, model]), { instanceId, model }]),
  );
  for (const { instanceId, model } of targets.values()) {
    if (!start.project) throw new Error(NO_PROJECT);
    const { environmentId: environment } = ref;
    const target = { environment, project: start.project, instance: instanceId, model };
    await pickerAt(config.picker).wake(target);
  }
  // Read only now, because the user may have changed it while the Boxa was starting.
  const shown = shownModes.get(keyOf(ref))?.mode ?? null;
  if (mode !== undefined && shown !== null && isLower(shown, mode)) throw new Error(MODE_CHANGED);
  const onHost = start.selections.some(({ instanceId }) => instanceKind(instanceId) === "host");
  if (onHost && mode !== undefined && isLower(HOST_CEILING, mode)) throw new Error(HIGHER_ON_HOST);
  const highest = lowestOf([shown ?? mode ?? null, onHost ? HOST_CEILING : null]);
  if (highest === null) return;
  const running = start.mayJoinTurn ? runningMode(t3?.projection(ref) ?? null) : null;
  if (running !== null && isLower(highest, running)) throw new Error(HIGHER_RUNNING);
  await lowerOnServer(ref, highest, SERVER_KEEPS_MODE);
}

interface Target<Input> {
  readonly environmentId: ScopedThreadRef["environmentId"];
  readonly input: Input;
}
type ThreadTarget = Target<{ readonly threadId: ThreadId }>;
const refOf = ({ environmentId, input }: ThreadTarget): ScopedThreadRef => ({
  environmentId,
  threadId: input.threadId,
});

/**
 * `check` returns null when the command may run right away. A failed check fails the command. `done`
 * is told about a command that the server took, with its answer.
 */
function checked<W, A, E>(
  command: AtomCommand<W, A, E>,
  check: (target: W, config: BoxaSendConfig) => Promise<void> | null,
  done: (target: W, result: A) => void = () => {},
): AtomCommand<W, A, E> {
  const run: typeof command.run = (registry, target) =>
    Effect.map(command.run(registry, target), (result) => {
      done(target, result);
      return result;
    });
  return {
    label: command.label,
    run: (registry, target) =>
      Effect.suspend(() => {
        const config = readBoxaSendConfig();
        const pending = config && check(target, config);
        if (pending === null) return run(registry, target);
        // Callers show the message of any failure, whatever its class.
        return Effect.tryPromise({ try: () => pending, catch: (error) => error as E }).pipe(
          Effect.flatMap(() => run(registry, target)),
        );
      }),
  };
}

/** A start in an existing thread, with its own agent unless `selections` names others. */
function startIn(
  config: BoxaSendConfig,
  target: ThreadTarget,
  more: Partial<Pick<Start, "selections" | "mode" | "mayJoinTurn">> = {},
): Promise<void> | null {
  const ref = refOf(target);
  const shell = t3?.shell(ref);
  const selections = more.selections ?? (shell ? [shell.modelSelection] : []);
  if (!selections.some(isLab)) return null;
  return prepare(config, { ref, project: shell?.projectId, ...more, selections });
}

function queueStart(
  config: BoxaSendConfig,
  target: Target<{ readonly threadId: ThreadId; readonly runId?: string }>,
) {
  const thread = t3?.projection(refOf(target)) ?? null;
  const { runId } = target.input;
  const runs = queuedRuns(thread).filter(({ id }) => runId === undefined || id === runId);
  return startIn(
    config,
    target,
    thread === null || runs.length === 0
      ? {}
      : { selections: runs.map((run) => selectionOf(thread, run)) },
  );
}

/** T3's thread commands with the check in front of those that can start the agent. */
export function guardThreadCommands<Native extends Commands>(
  native: Native,
  registry: AtomRegistry.AtomRegistry,
  readers: ThreadReaders,
): Native {
  t3 = { ...readers, registry, setRuntimeMode: native.setRuntimeMode };
  return {
    ...native,
    setRuntimeMode: checked(
      native.setRuntimeMode,
      (target) => {
        const raises = isLower(HOST_CEILING, target.input.runtimeMode);
        if (!raises || !hasHostQueue(readers.projection(refOf(target)))) return null;
        return Promise.reject(new Error(HIGHER_WITH_HOST_QUEUE));
      },
      (target, change) => rememberSet(refOf(target), target.input.runtimeMode, change),
    ),
    startTurn: checked(native.startTurn, (target, config) => {
      const { input } = target;
      const created = input.bootstrap?.createThread;
      const selection = input.modelSelection ?? created?.modelSelection;
      const more = {
        mode: input.runtimeMode,
        ...(selection === undefined ? {} : { selections: [selection] }),
      };
      if (created === undefined) return startIn(config, target, more);
      if (!isLab(selection)) return null;
      const { projectId: project } = created;
      return prepare(config, { ref: refOf(target), project, selections: [], ...more });
    }),
    resumeThreadQueue: checked(native.resumeThreadQueue, (target, config) =>
      queueStart(config, target),
    ),
    // The Boxa of a running turn is awake.
    promoteQueuedRun: checked(native.promoteQueuedRun, (target) => {
      const ref = refOf(target);
      const running = runningMode(readers.projection(ref));
      const shown = shownModes.get(keyOf(ref))?.mode;
      if (!running || !shown || !isLab(readers.shell(ref)?.modelSelection)) return null;
      return isLower(shown, running) ? Promise.reject(new Error(HIGHER_RUNNING)) : null;
    }),
    editQueuedRun: checked(native.editQueuedRun, (target) => {
      const moved = target.input.modelSelection;
      if (!moved || instanceKind(moved.instanceId) !== "host") return null;
      return lowerOnServer(refOf(target), HOST_CEILING, HIGHER_ON_HOST);
    }),
    // The others go into the turn that asked. This one becomes a message.
    respondToUserInput: checked(native.respondToUserInput, (target, config) => {
      const { requestId, modelSelection } = target.input;
      const request = readers
        .projection(refOf(target))
        ?.runtimeRequests.find(({ id }) => id === requestId);
      if (request?.responseCapability.type !== "message") return null;
      return startIn(config, target, {
        mayJoinTurn: true,
        ...(modelSelection === undefined ? {} : { selections: [modelSelection] }),
      });
    }),
    resolveGuestMessage: checked(native.resolveGuestMessage, (target, config) =>
      target.input.decision === "send" ? startIn(config, target) : null,
    ),
    retryWorkspacePreparation: checked(native.retryWorkspacePreparation, (target, config) =>
      startIn(config, target),
    ),
  };
}

/**
 * The composer checks its messages itself and only then calls this one. Left is a message that would
 * go into a turn still running in a higher mode, because the user lowered it during that turn.
 */
export const guardComposerTurn = <A, E>(
  startTurn: AtomCommand<Parameters<Commands["startTurn"]["run"]>[1], A, E>,
): typeof startTurn =>
  checked(startTurn, (target) => {
    const { dispatchMode = "auto", runtimeMode, modelSelection, bootstrap } = target.input;
    if (bootstrap || (dispatchMode !== "auto" && dispatchMode !== "steer")) return null;
    const ref = refOf(target);
    if (!isLab(modelSelection ?? t3?.shell(ref)?.modelSelection)) return null;
    const running = runningMode(t3?.projection(ref) ?? null);
    if (running === null || !isLower(runtimeMode, running)) return null;
    return Promise.reject(new Error(HIGHER_RUNNING));
  });
