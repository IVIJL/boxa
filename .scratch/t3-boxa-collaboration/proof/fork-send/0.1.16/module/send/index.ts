// oxlint-disable t3code/no-untranslated-copy -- Boxa's copy is English and not in T3's catalog.
// The public entry of the module. T3 files import only from here.
import { useLayoutEffect, useRef, useSyncExternalStore } from "react";

import {
  chooseMode,
  choicesVersion,
  isGranted,
  readLowerChoice,
  revokeOtherGrants,
  subscribeChoices,
} from "./choices";
import { readBoxaSendConfig } from "./config";
import { pickerAt } from "./picker";
import {
  allowedModes,
  defaultMode,
  instanceKind,
  registeredProject,
  resolveMode,
  scopeKey,
  SUPERVISED,
  type PickerSnapshot,
  type SendScope,
} from "./policy";
import {
  cancelHeldSend,
  holdComposer,
  showProgress,
  showWarning,
  type ComposerHandleRef,
  type ComposerThreadTarget,
  type ModelSelection,
  type RuntimeMode,
  type ServerProvider,
} from "./t3";

const NOT_SENT = "Message not sent";
const CHANGED =
  "The message, agent or permissions changed while Boxa was being checked. Review and send again.";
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
      message: "This Project's Boxa is asleep. It starts when you send a message.",
    };
  });
}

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
   * its draft changed, because the user's choice is not part of that draft.
   */
  readonly modeChanged: () => boolean;
}

export function useBoxaSend(input: {
  readonly environmentId: string;
  readonly threadKey: string;
  readonly draftTarget: ComposerThreadTarget;
  readonly thread: { readonly id: string; readonly projectId: string | null } | undefined;
  readonly projectId: string | null;
  readonly provider: ServerProvider | null;
  readonly multipleModels: boolean;
  readonly runtimeMode: RuntimeMode;
  readonly composerRef: ComposerHandleRef;
  readonly reportError: (message: string) => void;
}): BoxaSend {
  const { environmentId, threadKey, projectId, provider, multipleModels, composerRef } = input;
  const { config, picker, snapshot } = useLab();
  useSyncExternalStore(subscribeChoices, choicesVersion);
  const instance = provider?.instanceId ?? null;
  const kind = instanceKind(instance);
  const scope: SendScope = {
    environment: environmentId,
    project: projectId,
    thread: threadKey,
    instance,
  };
  const key = scopeKey(scope);
  const allowed = config && allowedModes(config, snapshot, scope, provider?.supportedRuntimeModes);

  let runtimeMode = input.runtimeMode;
  if (config && (multipleModels || instance === null)) runtimeMode = SUPERVISED;
  else if (config && allowed && kind !== "other") {
    runtimeMode = resolveMode({
      fallback: defaultMode(config, snapshot, scope),
      lower: readLowerChoice(scope),
      granted: isGranted(scope),
      allowed,
    });
  }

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

  const refuse = (message: string): false => {
    input.reportError(message);
    return false;
  };

  return {
    runtimeMode,
    modeChange: (native) => (mode) => {
      if (!config || (kind === "other" && !multipleModels)) return native(mode);
      if (multipleModels || !allowed?.includes(mode)) return;
      cancelHeldSend(input.draftTarget);
      chooseMode(scope, mode);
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
      if (kind === "host" && isGranted(scope)) return null;
      if (projectId === null || input.thread?.projectId !== projectId) {
        return Promise.resolve(refuse("This thread does not belong to the selected Project."));
      }
      const target = { environment: environmentId, project: projectId, instance };
      const started = visit.current.count;
      const check = async () => {
        const sleeping =
          kind === "boxa" && registeredProject(snapshot, environmentId, projectId)?.sleeping;
        const hideProgress = sleeping ? showProgress("Starting this Project's Boxa…") : undefined;
        try {
          const draftReady = await holdComposer(
            threadKey,
            input.draftTarget,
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
        } finally {
          hideProgress?.();
        }
      };
      return check();
    },
    modeChanged: () =>
      config !== null && live.current?.threadKey === threadKey && live.current.mode !== runtimeMode,
  };
}
