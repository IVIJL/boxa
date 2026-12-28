// The public entry of the module. T3 files import only from here.
import { useEffect, useLayoutEffect, useSyncExternalStore } from "react";

import { readBoxaSendConfig } from "../send/config";
import { pickerAt } from "../send/picker";
import { instanceKind } from "../send/policy";
import { OFFLINE } from "../send/texts";
import {
  clear,
  fail,
  finish,
  focusLeft,
  giveBack,
  hold,
  noteAct,
  readNotice,
  say,
  subscribeNotice,
  wantsFocus,
} from "./notice";
import { waitForPrompt } from "./prompt";
import {
  checkProvider,
  observeShell,
  type EnvironmentId,
  type ScopedThreadRef,
  type TerminalSessionSnapshot,
} from "./t3";
import {
  CHECKING_BOXA,
  ENDED,
  HOW_TO_WRITE,
  NOT_OPENED,
  NOT_RUN,
  OPENING,
  REFUSED,
  STARTING_BOXA,
  startQuestion,
  TERMINAL_LABEL,
} from "./texts";

const SAY_CHECKING_MS = 550;
const CHECK_AGENTS_MS = 25_000;
/** No second attempt this soon after the first, however fast it went. */
const DOUBLE_CLICK_MS = 700;

/** One thread or draft on screen. A new one on every visit, so an old attempt cannot continue in it. */
interface View {
  readonly environment: string;
  readonly project: string;
  readonly threadId: string;
  readonly draft: boolean;
}
const views = new Set<View>();
const busy = new WeakSet<View>();
const visibleView = (): View | undefined => (views.size === 1 ? [...views][0] : undefined);

/** Tells the module which thread the main chat shows. `enabled` is false for every other chat. */
export function useBoxaTerminal(input: {
  readonly enabled: boolean;
  readonly environmentId: EnvironmentId;
  readonly thread: { readonly id: string; readonly projectId: string | null } | undefined;
  readonly projectId: string | null;
  readonly draft: boolean;
}): void {
  const { enabled, environmentId: environment, projectId: project, draft } = input;
  const threadId = input.thread?.id;
  const known = enabled && project !== null && input.thread?.projectId === project;
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- publishes the committed thread to the shortcut and to attempts that outlive the render
  useLayoutEffect(() => {
    if (!known || !threadId || !project || !readBoxaSendConfig()) return;
    const view: View = { environment, project, threadId, draft };
    views.add(view);
    return () => {
      views.delete(view);
      clear(view);
    };
  }, [known, environment, project, threadId, draft]);
}

function viewOf(ref: ScopedThreadRef): View | undefined {
  const view = visibleView();
  return view?.environment === ref.environmentId && view.threadId === ref.threadId
    ? view
    : undefined;
}

async function checkAgents(environment: string, instances: ReadonlyArray<string>): Promise<void> {
  const checks = instances
    .filter((instance) => instanceKind(instance) === "boxa")
    .map((instance) => checkProvider(environment, instance));
  let timeout: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    Promise.allSettled(checks),
    new Promise((resolve) => {
      timeout = setTimeout(resolve, CHECK_AGENTS_MS);
    }),
  ]);
  clearTimeout(timeout);
}

/**
 * Makes sure the Boxa of the view runs, after the user agreed to start it, and then calls `next`.
 * Never does so for another thread than the one it was asked in.
 */
async function attempt(view: View, external: boolean, next?: () => Promise<void> | void) {
  if (busy.has(view)) return;
  busy.add(view);
  const since = performance.now();
  const isLive = () => visibleView() === view;
  const picker = pickerAt(readBoxaSendConfig()?.picker ?? null);
  const { environment, project } = view;
  const target = { environment, project, thread: view.draft ? null : view.threadId, external };
  hold(view);
  const checking = setTimeout(() => say(view, CHECKING_BOXA), SAY_CHECKING_MS);
  try {
    const { sleeping, ready, name, compose } = await picker.terminal({ ...target, step: "check" });
    clearTimeout(checking);
    if (!isLive()) return;
    if (sleeping === true) {
      // Everything waits for the answer, so nothing typed can go anywhere else.
      if (!window.confirm(startQuestion(String(name), compose === true))) {
        fail(view, REFUSED);
        return;
      }
      if (!isLive()) return;
      say(view, STARTING_BOXA);
      await picker.startForTerminal(target, (instances) => checkAgents(environment, instances));
      if (!isLive()) return;
    } else if (ready !== true) throw new Error(OFFLINE);
    if (external) {
      const tab = await picker.terminal({ ...target, step: "open" });
      if (tab.ready !== true) throw new Error(OFFLINE);
      finish(view);
      return;
    }
    say(view, OPENING);
    await next?.();
  } catch (error) {
    if (isLive()) fail(view, error instanceof Error ? error.message : String(error));
  } finally {
    clearTimeout(checking);
    setTimeout(() => busy.delete(view), DOUBLE_CLICK_MS - (performance.now() - since));
  }
}

/** Waits for the prompt and says so when the shell ends before it. */
async function promptOf(view: View, shell: TerminalSessionSnapshot): Promise<boolean> {
  const ref = { environmentId: view.environment, threadId: view.threadId } as ScopedThreadRef;
  const state = await waitForPrompt(shell, (listener) =>
    observeShell(ref, shell.terminalId, listener),
  );
  if (visibleView() !== view) return false;
  if (state === "ended") fail(view, ENDED);
  return state === "ready";
}

/** What T3 answers to opening a terminal. */
type Opened =
  | { readonly _tag: "Success"; readonly value: TerminalSessionSnapshot }
  | { readonly _tag: "Failure" };

/** `open` is T3's own way to open a terminal. Outside of the Lab it runs right away. */
export function openInBoxa(
  ref: ScopedThreadRef,
  open: () => Promise<Opened> | null | undefined | void,
): void {
  const view = viewOf(ref);
  if (!view) return void open();
  void attempt(view, false, () => {
    // A second attempt need not wait for the prompt of this one.
    void open()?.then((opened) => {
      if (opened._tag === "Success") return promptOf(view, opened.value);
      if (visibleView() === view) fail(view, NOT_OPENED);
    });
  });
}

/**
 * `run` is T3's own way to run a command. It asks `beforeWrite` right before it types the command,
 * and does not type it when that gives a reason.
 */
export function runInBoxa(
  ref: ScopedThreadRef,
  run: (
    beforeWrite?: (shell: TerminalSessionSnapshot) => Promise<string | null>,
  ) => Promise<unknown>,
): void {
  const view = viewOf(ref);
  if (!view) return void run();
  void attempt(view, false, async () => {
    let opened = false;
    await run(async (shell) => {
      opened = true;
      return shell.threadId === view.threadId && (await promptOf(view, shell)) ? null : NOT_RUN;
    });
    if (!opened && visibleView() === view) fail(view, NOT_OPENED);
  });
}

function onKeyDown(event: KeyboardEvent): void {
  if (!event.isTrusted || !event.ctrlKey || !event.altKey || event.shiftKey || event.metaKey)
    return;
  if (event.code !== "KeyJ" || event.getModifierState("AltGraph")) return;
  if (event.isComposing || event.defaultPrevented || document.hidden) return;
  if (document.querySelector('dialog[open],[aria-modal="true"]')) return;
  const view = visibleView();
  if (!view) return;
  event.preventDefault();
  event.stopPropagation();
  if (!event.repeat) void attempt(view, true);
}

/** Mounted once above every route: the shortcut for a tab in WezTerm, and what an attempt says. */
export function BoxaTerminal() {
  const notice = useSyncExternalStore(subscribeNotice, readNotice);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- listens for the shortcut and for what the user does on the window while the app is mounted
  useEffect(() => {
    if (!readBoxaSendConfig()) return;
    window.addEventListener("pointerdown", noteAct, true);
    window.addEventListener("keydown", noteAct, true);
    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.removeEventListener("pointerdown", noteAct, true);
      window.removeEventListener("keydown", noteAct, true);
      window.removeEventListener("keydown", onKeyDown, true);
    };
  }, []);
  if (!notice) return null;
  const { id, text, failed } = notice;
  return (
    // T3 leaves the keys of an "application" alone, also when its window gets the focus back.
    <div
      key={id}
      ref={(element) => {
        if (element && wantsFocus()) element.focus({ preventScroll: true });
      }}
      role="application"
      aria-label={TERMINAL_LABEL}
      data-boxa-terminal
      tabIndex={-1}
      className="fixed top-24 left-1/2 z-50 -translate-x-1/2 rounded-lg px-4 py-2.5 text-xs outline-none"
      style={{ background: "#193e36", color: "#c8f4e3", opacity: text === null ? 0 : 1 }}
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Escape") giveBack();
        else if (event.key === " ") event.preventDefault();
      }}
      onBlur={({ currentTarget }) => {
        queueMicrotask(() => {
          if (document.activeElement !== currentTarget && focusLeft(id)) currentTarget.focus();
        });
      }}
    >
      <div role={failed ? "alert" : "status"}>{text}</div>
      {failed ? <div className="opacity-70">{HOW_TO_WRITE}</div> : null}
    </div>
  );
}
