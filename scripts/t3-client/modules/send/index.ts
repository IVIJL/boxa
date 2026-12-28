// oxlint-disable t3code/no-untranslated-copy -- Boxa's copy is English and not in T3's catalog.
// The public entry of the module. T3 files import only from here.
import { useLayoutEffect, useRef, useSyncExternalStore } from "react";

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

const NOT_SENT = "Message not sent";
const CHANGED =
  "The message, agent or permissions changed while Boxa was being checked. Review and send again.";
const MODE_CHANGED =
  "Permissions changed before the message left. Check the mode on screen and send again.";
const LEFT = "You left the thread while Boxa was being checked. The message is still in its draft.";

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
    const asleep = kind === "boxa" && entry?.sleeping && entry.instances.includes(instance);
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
      message:
        snapshot.starting === project
          ? "Starting this Project's Boxa…"
          : "This Project's Boxa is asleep. It starts when you send a message.",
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
  readonly environmentId: string;
  readonly threadKey: string;
  readonly draftTarget: ComposerThreadTarget;
  readonly thread: { readonly id: string; readonly projectId: string | null } | undefined;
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
  readonly reportError: (message: string) => void;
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
  const saved = lowestOf([draftMode, storedMode, supervisedInTab ? SUPERVISED : null]);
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
    saved !== null &&
    isLower(saved, draftMode ?? "full-access");
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- brings a lower choice from another tab or the compiled Lab into T3's draft, the one place every client reads
  useLayoutEffect(() => {
    if (adopts && (draftHasContent || !mayReplaceOtherTabsDraft())) {
      setDraftMode(draftTarget, saved);
    }
  }, [adopts, draftHasContent, draftTarget, saved]);
  const supervisedOnHost = config !== null && kind === "host" && saved === SUPERVISED;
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
      forgetStoredMode(draftTarget);
      if (kind !== "host") return native(mode);
      chooseOnHost(scope, mode === "auto" ? "auto" : "supervised");
      // Auto goes into the draft only in place of a lower choice, which would win otherwise.
      if (mode !== "auto" || (draftMode !== null && isLower(draftMode, mode))) return native(mode);
      cancelHeldSend(draftTarget);
      requestAnimationFrame(() => composerRef.current?.focusAtEnd());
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
        return Promise.resolve(refuse("This thread does not belong to the selected Project."));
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
