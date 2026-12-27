import { instanceKind, scopeKey, type SendScope } from "./policy";

/**
 * What the user picked for an agent on HOST and T3's draft must not hold. The draft keeps a lower
 * choice. Auto picked by hand lives in page memory only, as in the compiled Lab, so it never
 * becomes the permanent mode of the thread.
 */
const grants = new Map<string, string>();
const listeners = new Set<() => void>();
let version = 0;

function changed(): void {
  version += 1;
  for (const listener of listeners) listener();
}

export function subscribeHostChoices(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
export const hostChoicesVersion = (): number => version;

/**
 * The compiled Lab does not read the draft on HOST. It keeps Supervised under this key of the tab
 * (`useHostChoice` in wake.js). Reading it can only lower a mode, and writing it keeps a tab
 * Supervised that gets the compiled Lab after a switch.
 */
const compiledLabKey = (scope: string): string => `boxa.supervised:${scope}`;

function tabStorage(use: (storage: Storage) => boolean): boolean {
  try {
    return use(sessionStorage);
  } catch {
    return false;
  }
}

export const isAutoGranted = (scope: SendScope): boolean =>
  grants.get(scope.thread) === scopeKey(scope);

export const isSupervisedInCompiledLab = (scope: SendScope): boolean =>
  instanceKind(scope.instance) === "host" &&
  tabStorage((storage) => storage.getItem(compiledLabKey(scopeKey(scope))) === "1");

/** For a tab that shows Supervised from T3's draft, where the compiled Lab would show its default. */
export function keepSupervisedInCompiledLab(scope: string): void {
  tabStorage((storage) => {
    storage.setItem(compiledLabKey(scope), "1");
    return true;
  });
}

export function chooseOnHost(scope: SendScope, mode: "auto" | "supervised"): void {
  const key = scopeKey(scope);
  if (mode === "auto") {
    grants.set(scope.thread, key);
    tabStorage((storage) => {
      storage.removeItem(compiledLabKey(key));
      return true;
    });
  } else {
    grants.delete(scope.thread);
    keepSupervisedInCompiledLab(key);
  }
  changed();
}

/** `keep` is the scope on screen. Moving a thread to another provider, Project or several models ends its grant for good. */
export function revokeOtherGrants(thread: string, keep: string | null): void {
  const granted = grants.get(thread);
  if (granted === undefined || granted === keep) return;
  grants.delete(thread);
  changed();
}
