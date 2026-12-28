// Where the keys go until a terminal has them. T3 types into its composer when nothing else has the
// focus, so a command meant for a terminal that did not open would become a message for an agent.
export interface Notice {
  /** Another one takes the focus anew. */
  readonly id: number;
  /** Null while it is too early to say anything. */
  readonly text: string | null;
  readonly failed: boolean;
  /** The view it belongs to. */
  readonly owner: object;
}

let current: Notice | null = null;
let ids = 0;
/** What had the focus before, for a terminal that opens elsewhere and for a user who gives up. */
let previous: Element | null = null;
/** The user did something else than typing, so the focus may go where that leads. */
let letGo = false;
/** An older event is what asked for the terminal. */
let heldAt = 0;
const listeners = new Set<() => void>();

export const readNotice = (): Notice | null => current;
export function subscribeNotice(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
function publish(next: Notice | null): void {
  current = next;
  for (const listener of listeners) listener();
}

export function hold(owner: object): void {
  if (!current) previous = document.activeElement;
  letGo = false;
  heldAt = performance.now();
  publish({ id: ++ids, text: null, failed: false, owner });
}

export function say(owner: object, text: string): void {
  if (current?.owner === owner) publish({ ...current, text });
}

/** Says why there is no terminal, and takes the focus if the user did not go on to something else. */
export function fail(owner: object, text: string): void {
  if (!current) previous = null; // the terminal had it and is about to close
  publish({ id: letGo && current ? current.id : ++ids, text, failed: true, owner });
}

export const wantsFocus = (): boolean => !letGo;

export function clear(owner: object): void {
  if (current?.owner === owner) publish(null);
}

/** Gives the focus back to what had it before. */
export function giveBack(): void {
  letGo = true;
  if (previous instanceof HTMLElement && previous.isConnected && previous !== document.body) {
    previous.focus({ preventScroll: true });
  } else if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
}

/** The terminal opened outside of this page. */
export function finish(owner: object): void {
  if (current?.owner !== owner) return;
  if (!letGo) giveBack();
  clear(owner);
}

const TYPING_CHORDS = /^(?:[acvxz]|insert)$/i;
const MODIFIERS = /^(?:Control|Alt|AltGraph|Shift|Meta)$/;
const inTerminal = (target: unknown): boolean =>
  target instanceof Element && target.closest("[data-terminal-owner]") !== null;

/** Notes a click, Tab or a shortcut. Letters, Enter and a paste are meant for the terminal. */
export function noteAct(event: Event): void {
  if (event.timeStamp <= heldAt) return;
  if (inTerminal(event.target)) {
    if (event.type === "pointerdown") letGo = false;
    return;
  }
  if (event instanceof KeyboardEvent && event.key !== "Tab") {
    const chord = event.ctrlKey || event.altKey || event.metaKey;
    if (!chord || event.getModifierState("AltGraph")) return;
    if (MODIFIERS.test(event.key) || TYPING_CHORDS.test(event.key)) return;
  }
  letGo = true;
}

/** The focus left the notice. Returns whether the notice should take it back. */
export function focusLeft(id: number): boolean {
  if (current?.id !== id) return false;
  const opened = inTerminal(document.activeElement) && !current.failed;
  if (!letGo && !opened) return true;
  // The text of a start stays until its end. Everything else was said.
  if (opened || current.failed) clear(current.owner);
  return false;
}
