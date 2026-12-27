import { instanceKind, scopeKey, SUPERVISED, type SendScope } from "./policy";
import type { RuntimeMode } from "./t3";

/**
 * The user's own permission choices. T3's shared draft is not used for them, because it follows the
 * user to another provider. Auto on HOST lives in page memory only. A lower choice may also survive
 * a reload of the tab.
 */
const grants = new Map<string, string>();
const lowerChoices = new Map<string, RuntimeMode>();
const listeners = new Set<() => void>();
let version = 0;

const storageKey = (key: string) => `boxa.mode:${key}`;
const isMode = (value: string | null): value is RuntimeMode =>
  value === SUPERVISED || value === "auto-accept-edits" || value === "auto";

function changed(): void {
  version += 1;
  for (const listener of listeners) listener();
}

export function subscribeChoices(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
export const choicesVersion = (): number => version;

export const isGranted = (scope: SendScope): boolean =>
  grants.get(scope.thread) === scopeKey(scope);

export function readLowerChoice(scope: SendScope): RuntimeMode | null {
  const key = scopeKey(scope);
  const known = lowerChoices.get(key);
  if (known !== undefined) return known;
  try {
    const stored = sessionStorage.getItem(storageKey(key));
    return isMode(stored) ? stored : null;
  } catch {
    return null;
  }
}

export function chooseMode(scope: SendScope, mode: RuntimeMode): void {
  const key = scopeKey(scope);
  const lower =
    mode === "full-access" || (mode === "auto" && instanceKind(scope.instance) === "host")
      ? null
      : mode;
  if (lower === null) lowerChoices.delete(key);
  else lowerChoices.set(key, lower);
  try {
    if (lower === null) sessionStorage.removeItem(storageKey(key));
    else sessionStorage.setItem(storageKey(key), lower);
  } catch {
    // Without storage the choice still holds until the page reloads.
  }
  if (instanceKind(scope.instance) === "host" && mode === "auto") grants.set(scope.thread, key);
  else grants.delete(scope.thread);
  changed();
}

/** `keep` is the scope on screen. Moving a thread to another provider, Project or several models ends its grant for good. */
export function revokeOtherGrants(thread: string, keep: string | null): void {
  const granted = grants.get(thread);
  if (granted === undefined || granted === keep) return;
  grants.delete(thread);
  changed();
}
