// The only file of this module that imports T3 code. A renamed T3 export is fixed here.
import { type AtomCommandResult, settlePromise } from "@t3tools/client-runtime/state/runtime";
import type { RuntimeMode } from "@t3tools/contracts/providerPolicy";

import { draftSendState } from "../../components/chat/chatViewSend";
import {
  cancelHeldComposerSend,
  watchComposerSendEdits,
} from "../../components/chat/preparingComposerImages";
import { stackedThreadToast, toastManager } from "../../components/ui/toast";
import {
  COMPOSER_DRAFT_STORAGE_KEY,
  composerDraftHasUserContent,
  composerTargetKey,
  type ComposerThreadTarget,
  resolveComposerDraftKey,
  useComposerDraftStore,
} from "../../composerDraftStore";

export type { ModelSelection } from "@t3tools/contracts/modelSelection";
export type { ServerProvider } from "@t3tools/contracts/server";
export type { ComposerThreadTarget, RuntimeMode };
export type { ComposerHandleRef } from "../../composerHandleContext";

/** Shows a message that belongs to no visible thread. */
export function showWarning(title: string, description: string): void {
  toastManager.add(stackedThreadToast({ type: "warning", title, description }));
}

/** Shows progress until the returned function is called. */
export function showProgress(title: string): () => void {
  const id = toastManager.add({ type: "loading", title, timeout: 0 });
  return () => toastManager.close(id);
}

/** Drops a send that T3 still holds for images being compressed, as its own setters do. */
export function cancelHeldSend(draft: ComposerThreadTarget): void {
  cancelHeldComposerSend(composerTargetKey(draft));
}

/**
 * Waits as T3's own send helper does. T3's lock refuses another send from this composer meanwhile,
 * and its watcher reports whether the draft stayed as it was.
 */
export async function holdComposer(
  threadKey: string,
  draft: ComposerThreadTarget,
  pending: Promise<void>,
): Promise<boolean> {
  const { sendInFlight } = draftSendState(threadKey);
  const finishWatching = watchComposerSendEdits(draft);
  sendInFlight.current = true;
  let status: ReturnType<typeof finishWatching>;
  try {
    await pending;
  } finally {
    sendInFlight.current = false;
    status = finishWatching();
  }
  return status === "ready";
}

/** Whether the draft has anything in it, so that this tab writes the whole of it to storage anyway. */
export const useDraftHasContent = (draft: ComposerThreadTarget): boolean =>
  useComposerDraftStore((store) => composerDraftHasUserContent(store.getComposerDraft(draft)));

export const readDraftMode = (draft: ComposerThreadTarget): RuntimeMode | null =>
  useComposerDraftStore.getState().getComposerDraft(draft)?.runtimeMode ?? null;

export function setDraftMode(draft: ComposerThreadTarget, mode: RuntimeMode): void {
  useComposerDraftStore.getState().setRuntimeMode(draft, mode);
}

/**
 * The modes in T3's stored drafts. T3 reads its storage once, when the page loads, so a mode chosen
 * in another tab afterwards is known only from here.
 */
let storedModes: ReadonlyMap<string, RuntimeMode> | null = null;
let otherTabWrote = false;
const storedModeListeners = new Set<() => void>();

function readStoredModes(text: string | null): ReadonlyMap<string, RuntimeMode> {
  type Stored = {
    readonly state?: {
      readonly draftsByThreadKey?: Record<string, { readonly runtimeMode?: RuntimeMode }>;
    };
  };
  try {
    const drafts = (JSON.parse(text ?? "{}") as Stored).state?.draftsByThreadKey ?? {};
    return new Map(
      Object.entries(drafts).flatMap(([key, { runtimeMode }]) =>
        runtimeMode === undefined ? [] : [[key, runtimeMode]],
      ),
    );
  } catch {
    return new Map();
  }
}

/** Listens for the rest of the page's life, so nothing is missed while no thread is on screen. */
export function subscribeStoredModes(listener: () => void): () => void {
  if (storedModes === null) {
    storedModes = readStoredModes(localStorage.getItem(COMPOSER_DRAFT_STORAGE_KEY));
    window.addEventListener("storage", ({ key, newValue }) => {
      if (key !== COMPOSER_DRAFT_STORAGE_KEY) return;
      otherTabWrote = true;
      storedModes = readStoredModes(newValue);
      for (const notify of storedModeListeners) notify();
    });
  }
  storedModeListeners.add(listener);
  return () => storedModeListeners.delete(listener);
}

const storedModeKey = (draft: ComposerThreadTarget): string =>
  resolveComposerDraftKey(useComposerDraftStore.getState(), draft) ?? composerTargetKey(draft);

export const readStoredMode = (draft: ComposerThreadTarget): RuntimeMode | null =>
  storedModes?.get(storedModeKey(draft)) ?? null;

/** Another tab may have a newer version of this draft, which a write from here would replace. */
export const mayReplaceOtherTabsDraft = (): boolean => otherTabWrote;

/** The user just chose here, so what another tab stored before no longer counts. */
export function forgetStoredMode(draft: ComposerThreadTarget): void {
  const key = storedModeKey(draft);
  if (storedModes?.has(key)) {
    storedModes = new Map([...storedModes].filter(([other]) => other !== key));
  }
}

/**
 * Takes text that the server accepted out of the draft. What the user added after it stays, and so
 * does a draft that no longer starts with it.
 */
export function removeDeliveredText(
  draft: ComposerThreadTarget,
  delivered: string,
  show: (prompt: string) => void,
): void {
  const store = useComposerDraftStore.getState();
  const prompt = store.getComposerDraft(draft)?.prompt ?? "";
  if (!prompt.startsWith(delivered)) return;
  const added = prompt.slice(delivered.length);
  if (added !== "" && !/^\s/.test(added) && !/\s$/.test(delivered)) return;
  const rest = added.trimStart();
  store.setPrompt(draft, rest);
  show(rest);
}

export type Failure = Extract<AtomCommandResult<void, never>, { readonly _tag: "Failure" }>;

/** The result of `check` as T3's send expects it: null, or a failure that makes it restore the draft. */
export async function failureOf(check: () => void): Promise<Failure | null> {
  const result = await settlePromise(async () => check());
  return result._tag === "Failure" ? result : null;
}
