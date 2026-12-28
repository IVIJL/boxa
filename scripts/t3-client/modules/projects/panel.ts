// Whether Projekty is open, shared by the sidebar's button, the shortcut and the panel.
let open = false;
const listeners = new Set<() => void>();

export const isPanelOpen = (): boolean => open;

export function subscribePanel(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setPanelOpen(next: boolean): void {
  if (open === next) return;
  open = next;
  for (const listener of listeners) listener();
}

const isId = (value: unknown): value is string =>
  typeof value === "string" && /^[\w:-]{1,140}$/.test(value);

export type PanelMessage =
  | { readonly type: "close" | "quitting" | "quit-cancelled" }
  | { readonly type: "thread"; readonly path: string }
  /** `tag` marks the window for the picker's helper in Windows, which closes it if the page cannot. */
  | { readonly type: "quit"; readonly tag: string | null };

/** The few things the picker's page may ask for. It gets no arbitrary address or command through. */
export function readPanelMessage(data: unknown): PanelMessage | null {
  if (typeof data !== "object" || data === null) return null;
  const { type, environment, thread, windowTag } = data as Readonly<Record<string, unknown>>;
  switch (type) {
    case "close":
    case "quitting":
    case "quit-cancelled":
      return { type };
    case "thread":
      return isId(environment) && isId(thread)
        ? { type, path: `/${encodeURIComponent(environment)}/${encodeURIComponent(thread)}` }
        : null;
    case "quit":
      return {
        type,
        tag: typeof windowTag === "string" && /^[a-f0-9]{32}$/.test(windowTag) ? windowTag : null,
      };
    default:
      return null;
  }
}
