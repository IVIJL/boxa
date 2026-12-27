// The only file of this module that imports T3 code. A renamed T3 export is fixed here.
import { draftSendState } from "../../components/chat/chatViewSend";
import {
  cancelHeldComposerSend,
  watchComposerSendEdits,
} from "../../components/chat/preparingComposerImages";
import { stackedThreadToast, toastManager } from "../../components/ui/toast";
import { composerTargetKey, type ComposerThreadTarget } from "../../composerDraftStore";

export type { ModelSelection, RuntimeMode, ServerProvider } from "@t3tools/contracts";
export type { ComposerThreadTarget };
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
