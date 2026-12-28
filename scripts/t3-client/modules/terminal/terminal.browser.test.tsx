// oxlint-disable t3code/no-mock-soup-in-tests -- Fake are only the frame, which runs the Lab's own bridge.js, and T3's server.
import { useEffect } from "react";
import { expect, it, vi } from "vite-plus/test";
import { page, userEvent } from "vite-plus/test/browser";

import { shouldTypeToFocusComposer } from "../../components/chat/composerFocusRedirect";
import { render } from "../../../test/render";
import { pickerAt } from "../send/picker";
import { drainMessages, installLabTag, installPicker, labSettings } from "../send/testing/picker";
import { BoxaTerminal, openInBoxa, runInBoxa, useBoxaTerminal } from "./index";
import type * as T3 from "./t3";
import { ENDED, NOT_OPENED, NOT_RUN, REFUSED } from "./texts";

type Shell = T3.TerminalSessionSnapshot;
type Listener = Parameters<typeof T3.observeShell>[2];
const t3 = vi.hoisted(() => ({
  checkProvider: vi.fn<typeof T3.checkProvider>(),
  observeShell: vi.fn<typeof T3.observeShell>(),
}));
vi.mock("./t3", () => t3);
vi.mock("../send/frame", () => import("../send/testing/picker"));

const CLAUDE = "claudeAgent-p0123456789abcdef0123";
const CODEX = "codex-p0123456789abcdef0123";
const PROMPT = "\x1b[?2004h";
const refTo = (threadId: string) =>
  ({ environmentId: "env", threadId }) as unknown as T3.ScopedThreadRef;
const shellOf = (threadId: string, history = "") =>
  ({
    threadId,
    terminalId: "t1",
    pid: 1,
    status: "running",
    sessionGeneration: "g",
    history,
  }) as unknown as Shell;
const opened = (value: Shell) => ({ _tag: "Success" as const, value });

const composer = () => page.getByRole("textbox").element() as HTMLTextAreaElement;
const drawer = () => document.querySelector<HTMLElement>("[data-terminal-owner]")!;
const notice = () => document.querySelector<HTMLElement>("[data-boxa-terminal]");
const says = (text: string) => vi.waitFor(() => expect(notice()?.textContent).toContain(text));
const external = () => userEvent.keyboard("{Control>}{Alt>}j{/Alt}{/Control}");

interface Shown {
  readonly thread: string;
  readonly project?: string;
  readonly draft?: boolean;
  readonly enabled?: boolean;
}

async function open(sleeping: boolean, first: Shown = { thread: "one" }) {
  await using stack = new AsyncDisposableStack();
  const instances = [CLAUDE, CODEX, "claudeAgent-host"];
  const picker = stack.use(
    installPicker({
      environment: "env",
      projects: [
        { id: "shop", sleeping, instances },
        { id: "other", sleeping, instances: [CLAUDE] },
      ],
    }),
  );
  stack.use(installLabTag(labSettings(picker.origin)));
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  stack.defer(() => confirm.mockRestore());
  t3.checkProvider.mockReset().mockResolvedValue(undefined);
  let shell!: Listener;
  t3.observeShell.mockReset().mockImplementation((_ref, _id, listener) => {
    shell = listener;
    return () => {};
  });
  function Chat({ thread, project = "shop", draft = false, enabled = true }: Shown) {
    useBoxaTerminal({
      enabled,
      environmentId: "env" as T3.EnvironmentId,
      thread: { id: thread, projectId: project },
      projectId: project,
      draft,
    });
    // T3's own rule for letters typed while nothing has the focus.
    useEffect(() => {
      const redirect = (event: KeyboardEvent) => {
        if (shouldTypeToFocusComposer(event)) composer().value += event.key;
      };
      window.addEventListener("keydown", redirect, true);
      return () => window.removeEventListener("keydown", redirect, true);
    }, []);
    return (
      <>
        <textarea />
        <p>timeline</p>
        <div data-terminal-owner="drawer" tabIndex={0} />
      </>
    );
  }
  const app = (shown: Shown) => (
    <>
      <Chat {...shown} />
      <BoxaTerminal />
    </>
  );
  const screen = stack.use(await render(app(first), { router: false }));
  await userEvent.click(composer());
  const owned = stack.move();
  return {
    picker,
    confirm,
    steps: () => picker.terminals().map(({ step }) => step),
    show: (shown: Shown) => screen.rerender(app(shown)),
    print: (data: string, change = {}) =>
      shell({ ...shellOf(""), output: { chunks: [{ data }] }, ...change } as never),
    /** What the user types right after asking for a terminal. */
    typeCommand: async () => {
      await userEvent.keyboard("ls 1{Enter}");
      expect(composer().value).toBe("");
    },
    [Symbol.asyncDispose]: () => owned.disposeAsync(),
  };
}

it("asks for one tab in WezTerm and gives the focus back", async () => {
  await using lab = await open(false);
  await external();
  await external();
  await vi.waitFor(() => expect(lab.steps()).toEqual(["check", "open"]));
  await vi.waitFor(() => expect(notice()).toBeNull());
  expect(lab.picker.terminals()[1]).toEqual({
    action: "terminal",
    environment: "env",
    project: "shop",
    thread: "one",
    external: true,
    step: "open",
  });
  expect(document.activeElement).toBe(composer());
  expect(lab.confirm).not.toHaveBeenCalled();
});

it("sends no thread for a draft", async () => {
  await using lab = await open(false, { thread: "new", draft: true, project: "other" });
  await external();
  await vi.waitFor(() => expect(lab.steps()).toEqual(["check", "open"]));
  expect(lab.picker.terminals()).toMatchObject([
    { thread: null, project: "other" },
    { thread: null, project: "other" },
  ]);
});

it("leaves every other key, an open dialog and other chats alone", async () => {
  await using lab = await open(false);
  await userEvent.keyboard("{Control>}{Alt>}{Shift>}j{/Shift}{/Alt}{/Control}");
  await userEvent.keyboard("{Control>}{Alt>}k{/Alt}{/Control}");
  const shortcut = { ctrlKey: true, altKey: true, code: "KeyJ", key: "j", bubbles: true };
  window.dispatchEvent(new KeyboardEvent("keydown", shortcut));
  const dialog = document.createElement("dialog");
  document.body.append(dialog);
  dialog.showModal();
  await external();
  dialog.remove();
  await lab.show({ thread: "one", enabled: false });
  await external();
  const native = vi.fn();
  openInBoxa(refTo("one"), native);
  expect(native).toHaveBeenCalledTimes(1);
  await lab.show({ thread: "one" });
  openInBoxa(refTo("side chat"), native);
  expect(native).toHaveBeenCalledTimes(2);
  expect(lab.steps()).toEqual([]);
  expect(notice()).toBeNull();
});

it("tells that WezTerm is missing and keeps the command out of the message", async () => {
  await using lab = await open(false);
  const missing = "WezTerm se ve Windows nepodařilo najít.";
  lab.picker.onTerminal(async () => ({ error: missing }));
  await external();
  await says(missing);
  expect(lab.steps()).toEqual(["check"]);
  await lab.typeCommand();
  await userEvent.keyboard("{Escape}");
  await vi.waitFor(() => expect(notice()).toBeNull());
  await userEvent.keyboard("zpráva");
  expect(composer().value).toBe("zpráva");
});

it("opens the drawer once, and until it has the focus nothing typed goes anywhere", async () => {
  await using lab = await open(false);
  const launch = vi.fn(async () => opened(shellOf("one", PROMPT)));
  openInBoxa(refTo("one"), launch);
  openInBoxa(refTo("one"), launch);
  await vi.waitFor(() => expect(notice()).not.toBeNull());
  await lab.typeCommand();
  await vi.waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
  await lab.typeCommand();
  drawer().focus();
  await vi.waitFor(() => expect(notice()).toBeNull());
  expect(document.activeElement).toBe(drawer());
  expect(lab.steps()).toEqual(["check"]);
  expect(lab.picker.terminals()[0]).toMatchObject({ external: false });
});

it("starts nothing without consent, and the command typed next stays out of the message", async () => {
  await using lab = await open(true);
  lab.confirm.mockReturnValue(false);
  const launch = vi.fn();
  openInBoxa(refTo("one"), launch);
  await says(REFUSED);
  expect(lab.confirm.mock.calls).toEqual([
    ["Spustit Boxu „shop“ pro terminál?\nSpustí se i nastavený Docker Compose."],
  ]);
  await lab.typeCommand();
  expect(lab.steps()).toEqual(["check"]);
  expect(launch).not.toHaveBeenCalled();
  await userEvent.click(page.getByText("timeline"));
  await vi.waitFor(() => expect(notice()).toBeNull());
});

it("starts a sleeping Boxa once and has its agents checked, without waiting for them", async () => {
  await using lab = await open(true);
  const picker = pickerAt(lab.picker.origin);
  const agents = Promise.withResolvers<void>();
  t3.checkProvider.mockReturnValue(agents.promise);
  const launch = vi.fn();
  openInBoxa(refTo("one"), launch);
  await vi.waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
  expect(lab.steps()).toEqual(["check", "start"]);
  await vi.waitFor(() =>
    expect(t3.checkProvider.mock.calls).toEqual([
      ["env", CLAUDE],
      ["env", CODEX],
    ]),
  );
  expect(picker.snapshot()).toMatchObject({
    starting: "shop",
    projects: [{ sleeping: false }, {}],
  });
  agents.resolve();
  await vi.waitFor(() => expect(picker.snapshot().starting).toBeUndefined());
});

it("gives the reason of a failed start and opens nothing", async () => {
  await using lab = await open(true);
  const reason = "Boxa se nespustila.";
  lab.picker.onTerminal(async ({ step }) => (step === "start" ? { error: reason } : undefined));
  const launch = vi.fn();
  openInBoxa(refTo("one"), launch);
  await says(reason);
  await lab.typeCommand();
  expect(launch).not.toHaveBeenCalled();
  expect(t3.checkProvider).not.toHaveBeenCalled();
  expect(pickerAt(lab.picker.origin).snapshot().starting).toBeUndefined();
});

it.each(["check", "start"])(
  "opens nothing after a change of the thread during %s",
  async (held) => {
    await using lab = await open(true);
    const release = Promise.withResolvers<undefined>();
    lab.picker.onTerminal(async ({ step, thread }) =>
      step === held && thread === "one" ? release.promise : undefined,
    );
    const launch = vi.fn();
    openInBoxa(refTo("one"), launch);
    await vi.waitFor(() => expect(lab.steps()).toContain(held));
    await lab.show({ thread: "two" });
    expect(notice()).toBeNull();
    await lab.show({ thread: "one" });
    release.resolve(undefined);
    await vi.waitFor(() => expect(lab.steps()).toHaveLength(held === "check" ? 1 : 2));
    await drainMessages();
    expect(launch).not.toHaveBeenCalled();
    expect(lab.confirm).toHaveBeenCalledTimes(held === "check" ? 0 : 1);
    await external();
    await vi.waitFor(() => expect(lab.steps().at(-1)).toBe("open"));
  },
);

it("goes on in a minimized window, and a failure waits there for the user", async () => {
  await using lab = await open(true);
  using hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  await external();
  expect(lab.steps()).toEqual([]);
  hidden.mockReturnValue(false);
  const release = Promise.withResolvers<undefined>();
  lab.picker.onTerminal(async ({ step }) => (step === "start" ? release.promise : undefined));
  await external();
  await vi.waitFor(() => expect(lab.steps()).toEqual(["check", "start"]));
  hidden.mockReturnValue(true);
  release.resolve(undefined);
  await vi.waitFor(() => expect(lab.steps()).toEqual(["check", "start", "open"]));

  await lab.show({ thread: "two" });
  hidden.mockReturnValue(false);
  const failure = Promise.withResolvers<{ error: string }>();
  lab.picker.onTerminal(async () => failure.promise);
  await external();
  await vi.waitFor(() => expect(lab.steps()).toHaveLength(4));
  hidden.mockReturnValue(true);
  failure.resolve({ error: "Nejde to." });
  await says("Nejde to.");
  hidden.mockReturnValue(false);
  window.dispatchEvent(new Event("focus"));
  await lab.typeCommand();
  await says("Nejde to.");
});

it("lets the user go on writing a message while a Boxa starts", async () => {
  await using lab = await open(true);
  const release = Promise.withResolvers<{ error: string }>();
  lab.picker.onTerminal(async ({ step }) => (step === "start" ? release.promise : undefined));
  openInBoxa(refTo("one"), vi.fn());
  await says("Spouštím Boxu");
  await userEvent.click(composer());
  await userEvent.keyboard("zprá");
  release.resolve({ error: "Nejde to." });
  await says("Nejde to.");
  await userEvent.keyboard("va");
  expect(composer().value).toBe("zpráva");
});

it("takes the keys when a shell ends before its prompt and T3 closes the drawer", async () => {
  await using lab = await open(false);
  openInBoxa(refTo("one"), async () => opened(shellOf("one")));
  await vi.waitFor(() => expect(t3.observeShell).toHaveBeenCalledTimes(1));
  drawer().focus();
  await vi.waitFor(() => expect(notice()).toBeNull());
  lab.print("", { status: "exited" });
  await says(ENDED);
  composer().focus();
  await vi.waitFor(() => expect(document.activeElement).toBe(notice()));
  await lab.typeCommand();
});

it("says so when T3 cannot open the terminal", async () => {
  await using lab = await open(false);
  openInBoxa(refTo("one"), async () => ({ _tag: "Failure" }));
  await says(NOT_OPENED);
  await lab.typeCommand();
});

/** T3's own runner, as far as the module relies on it. */
function runner(shell: Shell) {
  const writes = vi.fn();
  const refusals: string[] = [];
  const click = () =>
    runInBoxa(refTo("one"), async (beforeWrite) => {
      drawer().focus();
      const refusal = await beforeWrite?.(shell);
      if (refusal) refusals.push(refusal);
      else writes();
    });
  return { writes, refusals, click };
}

it("runs a command once after the prompt of a slow shell, also after a double click", async () => {
  await using lab = await open(true);
  const { writes, refusals, click } = runner(shellOf("one"));
  click();
  click();
  await vi.waitFor(() => expect(t3.observeShell).toHaveBeenCalledTimes(1));
  lab.print("profile loaded\r\n");
  click();
  await drainMessages();
  expect(writes).not.toHaveBeenCalled();
  lab.print(PROMPT);
  await vi.waitFor(() => expect(writes).toHaveBeenCalledTimes(1));
  expect(lab.steps()).toEqual(["check", "start"]);
  expect(refusals).toEqual([]);
});

it("runs a command once in a shell that waits, also after a double click", async () => {
  await using lab = await open(false);
  const { writes, click } = runner(shellOf("one", PROMPT));
  click();
  await vi.waitFor(() => expect(writes).toHaveBeenCalledTimes(1));
  click();
  await drainMessages();
  expect(writes).toHaveBeenCalledTimes(1);
  expect(lab.steps()).toEqual(["check"]);
  await vi.waitFor(() => {
    click(); // a later one is meant
    expect(writes).toHaveBeenCalledTimes(2);
  });
});

it("runs nothing after a refusal, a change of the thread or the end of the shell", async () => {
  await using lab = await open(true);
  lab.confirm.mockReturnValue(false);
  const { writes, refusals, click } = runner(shellOf("one"));
  click();
  await says(REFUSED);
  expect(t3.observeShell).not.toHaveBeenCalled();

  lab.confirm.mockReturnValue(true);
  await lab.show({ thread: "two" });
  await lab.show({ thread: "one" });
  click();
  await vi.waitFor(() => expect(t3.observeShell).toHaveBeenCalledTimes(1));
  await lab.show({ thread: "two" });
  await lab.show({ thread: "one" });
  lab.print(PROMPT);
  await vi.waitFor(() => expect(refusals).toEqual([NOT_RUN]));

  click();
  await vi.waitFor(() => expect(t3.observeShell).toHaveBeenCalledTimes(2));
  lab.print(PROMPT, { pid: 2 });
  await says(ENDED);
  expect(refusals).toEqual([NOT_RUN, NOT_RUN]);
  expect(writes).not.toHaveBeenCalled();
});
