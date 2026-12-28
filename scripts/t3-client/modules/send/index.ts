// The public entry of the module. T3 files import only from here, and state/threads.ts from commands.
import type { ThreadId, EnvironmentId } from "@t3tools/contracts/baseSchemas";
import { useLayoutEffect, useRef, useSyncExternalStore } from "react";

import { lowerQueue, showMode, wouldQueueRunHigher } from "./commands";
import { readBoxaSendConfig } from "./config";
import {
  chooseOnHost,
  isAutoGranted,
  isSupervisedInCompiledLab,
  keepSupervisedInCompiledLab,
  revokeOtherGrants,
  subscribeHostChoices,
} from "./hostChoice";
import { pickerAt } from "./picker";
import {
  allowedModes,
  defaultMode,
  instanceKind,
  isLower,
  lowestOf,
  registeredProject,
  resolveMode,
  scopeKey,
  SUPERVISED,
  type PickerSnapshot,
  type SendScope,
} from "./policy";
import {
  cancelHeldSend,
  type Failure,
  failureOf,
  forgetStoredMode,
  holdComposer,
  mayReplaceOtherTabsDraft,
  readDraftMode,
  readStoredMode,
  removeDeliveredText,
  setDraftMode,
  showWarning,
  subscribeStoredModes,
  useDraftHasContent,
  type ComposerHandleRef,
  type ComposerThreadTarget,
  type ModelSelection,
  type RuntimeMode,
  type ServerProvider,
} from "./t3";
import { ASLEEP, CHANGED, LEFT, MODE_CHANGED, NO_PROJECT, NOT_SENT, STARTING } from "./texts";

const EMPTY: PickerSnapshot = { environment: null, projects: [] };
const noSubscription = () => () => {};
const emptySnapshot = () => EMPTY;

function useLab() {
  const config = readBoxaSendConfig();
  const picker = config && pickerAt(config.picker);
  const snapshot = useSyncExternalStore(
    picker?.subscribe ?? noSubscription,
    picker?.snapshot ?? emptySnapshot,
  );
  return { config, picker, snapshot };
}

/**
 * Narrows what the composer offers for Lab instances, and says so when the Project's Boxa sleeps.
 * The model list and the errors of a running provider stay as T3 reports them.
 */
export function useBoxaProviders(
  providers: ReadonlyArray<ServerProvider>,
  environment: string,
  project: string | null,
  multipleModels: boolean,
): ReadonlyArray<ServerProvider> {
  const { config, snapshot } = useLab();
  if (!config) return providers;
  const entry = registeredProject(snapshot, environment, project);
  return providers.map((provider): ServerProvider => {
    if (multipleModels) return { ...provider, supportedRuntimeModes: [SUPERVISED] };
    const { instanceId: instance, supportedRuntimeModes } = provider;
    const kind = instanceKind(instance);
    if (kind === "other") return provider;
    const target = { environment, project, instance };
    const narrowed = {
      ...provider,
      supportedRuntimeModes: [...allowedModes(config, snapshot, target, supportedRuntimeModes)],
    };
    // After a start for a terminal T3 still shows what its last check found, until it checked again.
    const starting = snapshot.starting === project;
    const asleep =
      kind === "boxa" &&
      entry?.instances.includes(instance) &&
      (entry.sleeping || (starting && provider.status !== "ready"));
    if (!provider.enabled || !asleep) return narrowed;
    return {
      ...narrowed,
      installed: true,
      status: "warning",
      auth: { status: "unknown" },
      // Its models stay on offer although no check can reach it now.
      modelsRetained: provider.models.length > 0,
      // The notice changes in place. A toast's spinner, blur and transitions took so much of the CPU
      // where Chromium draws in software that the start itself got slower.
      message: starting ? STARTING : ASLEEP,
    };
  });
}

interface Reason {
  readonly requestId: string;
  /** What the server got, and the text of the draft it was made of. */
  readonly sent: string;
  readonly prompt: string;
  readonly showPrompt: (prompt: string) => void;
}
/** The last reason of each thread that the server has not confirmed. */
const unconfirmedReasons = new Map<string, Reason>();

export interface BoxaSend {
  /** The mode to show and to send. */
  readonly runtimeMode: RuntimeMode;
  /** Records a mode the user picked, or leaves it to T3's own handler. */
  readonly modeChange: (native: (mode: RuntimeMode) => void) => (mode: RuntimeMode) => void;
  /**
   * Null when T3 may send right away. Otherwise resolves to whether the message, exactly as the
   * user sent it, may go out now. The reason for a refusal is already on screen.
   */
  readonly beforeSend: (send: {
    readonly selection: ModelSelection;
    /** Sent for a thread that is no longer on screen, as after dictation. */
    readonly detached: boolean;
  }) => Promise<boolean> | null;
  /**
   * Whether another mode is on screen than the one being sent. T3 asks wherever it asks whether
   * its draft changed, because it compares only the content and does not know the Lab's default.
   */
  readonly modeChanged: () => boolean;
  /**
   * T3 clears the draft and then waits for uploads and for its server. This waits for the uploads
   * and gives a failure, which makes T3 restore the draft, if another mode is on screen by then.
   */
  readonly recheckMode: (uploads: Promise<unknown>) => Promise<Failure | null>;
  /** The last look, right before the message goes to the server. Throws like a failed command. */
  readonly requireSameMode: () => void;
  /**
   * The text went out as the reason of a declined approval. Clears it from the draft and keeps what
   * the user added meanwhile. Without the server's answer that waits until the thread shows the
   * reason, because a lost connection does not say whether it arrived. False when T3 should go on.
   */
  readonly clearDelivered: (reason: Reason & { readonly acknowledged: boolean }) => boolean;
}

export function useBoxaSend(input: {
  readonly environmentId: EnvironmentId;
  readonly threadKey: string;
  readonly draftTarget: ComposerThreadTarget;
  readonly thread:
    | {
        readonly id: ThreadId;
        readonly projectId: string | null;
        /** The mode the server has for it. */
        readonly runtimeMode: RuntimeMode;
        readonly lineage: { readonly parentThreadId: string | null };
      }
    | undefined;
  /** The thread's messages on the server. */
  readonly messages: ReadonlyArray<{ readonly id: string; readonly text: string }> | undefined;
  readonly projectId: string | null;
  readonly provider: ServerProvider | null;
  readonly multipleModels: boolean;
  /** The user's choice in T3's draft, which the compiled Lab reads for a Boxa too. */
  readonly draftMode: RuntimeMode | null;
  /** What T3 would use by itself. */
  readonly runtimeMode: RuntimeMode;
  readonly composerRef: ComposerHandleRef;
  /** Null removes the last one. */
  readonly reportError: (message: string | null) => void;
}): BoxaSend {
  const { environmentId, threadKey, projectId, provider, multipleModels, composerRef } = input;
  const { draftTarget, draftMode } = input;
  const { config, picker, snapshot } = useLab();
  const storedMode = useSyncExternalStore(config ? subscribeStoredModes : noSubscription, () =>
    config ? readStoredMode(draftTarget) : null,
  );
  const draftHasContent = useDraftHasContent(draftTarget);
  const instance = provider?.instanceId ?? null;
  const kind = instanceKind(instance);
  const scope: SendScope = {
    environment: environmentId,
    project: projectId,
    thread: threadKey,
    instance,
  };
  const key = scopeKey(scope);
  // Read through the store. A plain call here is cached by the React compiler for the same scope.
  const autoGranted = useSyncExternalStore(subscribeHostChoices, () => isAutoGranted(scope));
  const supervisedInTab = useSyncExternalStore(subscribeHostChoices, () =>
    isSupervisedInCompiledLab(scope),
  );
  const allowed = config && allowedModes(config, snapshot, scope, provider?.supportedRuntimeModes);

  // A choice made in another tab or in the compiled Lab can lower what this tab's draft says.
  const chosen = lowestOf([draftMode, storedMode, supervisedInTab ? SUPERVISED : null]);
  // A side chat or a fork goes on in the mode it was given until the user picks one in it.
  const { thread } = input;
  const inherited = thread?.lineage.parentThreadId ? thread.runtimeMode : null;
  const saved = chosen ?? (autoGranted ? null : inherited);
  let runtimeMode = input.runtimeMode;
  if (config && (multipleModels || instance === null)) runtimeMode = SUPERVISED;
  else if (config && allowed && kind !== "other") {
    runtimeMode = resolveMode({
      fallback: defaultMode(config, snapshot, scope),
      saved,
      autoGranted,
      allowed,
    });
  }
  const adopts =
    config !== null &&
    kind !== "other" &&
    !multipleModels &&
    chosen !== null &&
    isLower(chosen, draftMode ?? "full-access");
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- brings a lower choice from another tab or the compiled Lab into T3's draft, the one place every client reads
  useLayoutEffect(() => {
    if (adopts && (draftHasContent || !mayReplaceOtherTabsDraft())) {
      setDraftMode(draftTarget, chosen);
    }
  }, [adopts, draftHasContent, draftTarget, chosen]);
  const supervisedOnHost = config !== null && kind === "host" && chosen === SUPERVISED;
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- a tab that shows a lower choice from T3's draft keeps it when it gets the compiled Lab
  useLayoutEffect(() => {
    if (supervisedOnHost) keepSupervisedInCompiledLab(key);
  }, [supervisedOnHost, key]);

  // What is on screen now, for a check that outlives the render it started in.
  const live = useRef<{
    readonly threadKey: string;
    readonly mode: RuntimeMode;
    readonly multipleModels: boolean;
  } | null>(null);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- publishes the committed selection to a ref that a check reads after waiting for the picker
  useLayoutEffect(() => {
    live.current = { threadKey, mode: runtimeMode, multipleModels };
    return () => {
      live.current = null;
    };
  }, [threadKey, runtimeMode, multipleModels]);
  const threadId = thread?.id;
  const shows = config !== null && kind !== "other" && !multipleModels;
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- publishes the committed mode for T3's commands that go around the composer
  useLayoutEffect(
    () => (shows && threadId ? showMode({ environmentId, threadId }, runtimeMode) : undefined),
    [shows, environmentId, threadId, runtimeMode],
  );
  // Counts the scopes shown, so leaving one and coming back does not revive an old check.
  const visit = useRef({ key: "", count: 0 });
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- numbers the committed scope for a check that reads it after waiting for the picker
  useLayoutEffect(() => {
    visit.current = { key, count: visit.current.count + 1 };
  }, [key]);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- ends a grant in the page-wide store once this composer shows the thread with another agent
  useLayoutEffect(() => {
    // A provider list that is still loading is not a switch.
    if (multipleModels) revokeOtherGrants(threadKey, null);
    else if (instance !== null && projectId !== null) revokeOtherGrants(threadKey, key);
  }, [threadKey, projectId, instance, key, multipleModels]);

  const { messages } = input;
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- the server's own record of a declined approval ends the wait for its lost answer
  useLayoutEffect(() => {
    const reason = unconfirmedReasons.get(threadKey);
    const arrived = messages?.some(
      ({ id, text }) =>
        id === `approval-feedback:${reason?.requestId}` && text === reason?.sent.trim(),
    );
    if (!reason || !arrived) return;
    unconfirmedReasons.delete(threadKey);
    removeDeliveredText(draftTarget, reason.prompt, reason.showPrompt);
  }, [messages, threadKey, draftTarget]);

  const refuse = (message: string): false => {
    input.reportError(message);
    return false;
  };

  const modeChanged = () => {
    if (!config) return false;
    if (live.current?.threadKey === threadKey) return live.current.mode !== runtimeMode;
    if (kind === "other") return false;
    // The user left for another thread, perhaps right after lowering the mode in this one.
    const now = lowestOf([
      readDraftMode(draftTarget),
      readStoredMode(draftTarget),
      isSupervisedInCompiledLab(scope) ? SUPERVISED : null,
    ]);
    return now !== null && isLower(now, runtimeMode);
  };
  const requireSameMode = () => {
    if (modeChanged()) throw new Error(MODE_CHANGED);
  };

  return {
    runtimeMode,
    modeChange: (native) => (mode) => {
      if (!config || (kind === "other" && !multipleModels)) return native(mode);
      if (multipleModels || !allowed?.includes(mode)) return;
      const apply = () => {
        forgetStoredMode(draftTarget);
        if (kind !== "host") return native(mode);
        chooseOnHost(scope, mode === "auto" ? "auto" : "supervised");
        // Auto goes into the draft only in place of a lower choice, which would win otherwise.
        if (mode !== "auto" || (draftMode !== null && isLower(draftMode, mode))) {
          return native(mode);
        }
        cancelHeldSend(draftTarget);
        requestAnimationFrame(() => composerRef.current?.focusAtEnd());
      };
      const ref = threadId && { environmentId, threadId };
      if (!ref || !wouldQueueRunHigher(ref, mode)) return apply();
      // The screen shows the lower mode only once the queued messages have it too.
      const started = visit.current.count;
      const lower = async () => {
        try {
          await lowerQueue(ref, mode);
        } catch (error) {
          return refuse(error instanceof Error ? error.message : String(error));
        }
        input.reportError(null);
        if (visit.current.count === started) return apply();
        // T3's own handler already belongs to the thread the user went to.
        forgetStoredMode(draftTarget);
        if (kind === "host") chooseOnHost(scope, mode === "auto" ? "auto" : "supervised");
        setDraftMode(draftTarget, mode);
      };
      void lower();
    },
    beforeSend: ({ selection, detached }) => {
      if (!config || !picker || multipleModels) return null;
      if (kind === "other" && instanceKind(selection.instanceId) === "other") return null;
      if (kind === "host" && runtimeMode === SUPERVISED && selection.instanceId === instance) {
        return null;
      }
      if (detached) {
        showWarning(NOT_SENT, LEFT);
        return Promise.resolve(refuse(LEFT));
      }
      if (
        selection.instanceId !== instance ||
        live.current?.threadKey !== threadKey ||
        live.current.mode !== runtimeMode
      ) {
        return Promise.resolve(refuse(CHANGED));
      }
      if (kind === "host" && isAutoGranted(scope)) return null;
      if (projectId === null || input.thread?.projectId !== projectId) {
        return Promise.resolve(refuse(NO_PROJECT));
      }
      const target = { environment: environmentId, project: projectId, instance };
      const started = visit.current.count;
      const check = async () => {
        try {
          const draftReady = await holdComposer(
            threadKey,
            draftTarget,
            kind === "boxa"
              ? picker.wake({ ...target, model: selection.model })
              : picker.confirmProject(environmentId, projectId),
          );
          const now = live.current;
          if (now?.threadKey !== threadKey) {
            showWarning(NOT_SENT, LEFT);
            return refuse(LEFT);
          }
          const shown = composerRef.current?.getSendContext().selectedModelSelection;
          return (
            (draftReady &&
              visit.current.count === started &&
              now.mode === runtimeMode &&
              !now.multipleModels &&
              shown?.instanceId === selection.instanceId &&
              shown.model === selection.model) ||
            refuse(CHANGED)
          );
        } catch (error) {
          return refuse(error instanceof Error ? error.message : String(error));
        }
      };
      return check();
    },
    modeChanged,
    recheckMode: async (uploads) => {
      if (!config) return null;
      await uploads.catch(() => {}); // T3 reports a failed upload itself
      return failureOf(requireSameMode);
    },
    requireSameMode,
    clearDelivered: ({ acknowledged, ...reason }) => {
      if (!config) return false;
      if (acknowledged) {
        unconfirmedReasons.delete(threadKey);
        removeDeliveredText(draftTarget, reason.prompt, reason.showPrompt);
      } else {
        unconfirmedReasons.set(threadKey, reason);
      }
      return true;
    },
  };
}
