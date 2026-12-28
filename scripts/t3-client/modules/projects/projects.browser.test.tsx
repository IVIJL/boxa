import { expect, it, vi } from "vite-plus/test";
import { page, userEvent } from "vite-plus/test/browser";

import { render } from "../../../test/render";
import { pickerAt } from "../send/picker";
import { installLabTag, labSettings } from "../send/testing/picker";
import { BoxaProjects, BoxaProjectsButton } from "./index";

const ORIGIN = "http://127.0.0.1:39831";
const dialog = () => document.querySelector("dialog");
const frame = () => document.querySelector<HTMLIFrameElement>("dialog iframe")!;
const button = () => document.querySelector<HTMLButtonElement>("[data-boxa-picker]");
const draft = () => page.getByRole("textbox").element();

async function openLab() {
  await using stack = new AsyncDisposableStack();
  stack.use(installLabTag(labSettings(ORIGIN)));
  const refresh = vi.spyOn(pickerAt(ORIGIN), "refresh").mockReturnValue();
  stack.defer(() => refresh.mockRestore());
  const openPath = vi.fn();
  stack.use(
    await render(
      <>
        <textarea defaultValue="koncept" />
        <BoxaProjectsButton />
        <BoxaProjects openPath={openPath} />
      </>,
    ),
  );
  const owned = stack.move();
  return { refresh, openPath, [Symbol.asyncDispose]: () => owned.disposeAsync() };
}

/** What the picker's page posts, by default from its own frame and origin. */
function post(data: unknown, from: { origin?: string; source?: Window | null } = {}) {
  window.dispatchEvent(
    new MessageEvent("message", { data, origin: ORIGIN, source: frame().contentWindow, ...from }),
  );
}
const shortcut = () => userEvent.keyboard("{Alt>}{Shift>}{p}{/Shift}{/Alt}");
const escape = () => {
  const cancel = new Event("cancel", { cancelable: true });
  dialog()!.dispatchEvent(cancel);
  return !cancel.defaultPrevented;
};

it("opens by button and shortcut, closes with Escape, and gives the focus back", async () => {
  await using lab = await openLab();
  await userEvent.click(button()!);
  await vi.waitFor(() => expect(dialog()?.open).toBe(true));
  expect(frame().src).toBe(`${ORIGIN}/`);
  expect(frame().referrerPolicy).toBe("no-referrer");
  await shortcut();
  expect(document.querySelectorAll("dialog")).toHaveLength(1);
  post({ type: "close" });
  await vi.waitFor(() => expect(dialog()).toBeNull());
  expect(document.activeElement).toBe(button());
  expect(lab.refresh).toHaveBeenCalledTimes(1);

  await userEvent.click(draft());
  await shortcut();
  await vi.waitFor(() => expect(dialog()?.open).toBe(true));
  dialog()!.focus();
  await userEvent.keyboard("{Escape}");
  await vi.waitFor(() => expect(dialog()).toBeNull());
  expect(document.activeElement).toBe(draft());
  expect(draft()).toHaveValue("koncept");
  expect(lab.refresh).toHaveBeenCalledTimes(2);
});

it("opens the thread the picker names and nothing else", async () => {
  await using lab = await openLab();
  await shortcut();
  await vi.waitFor(() => expect(dialog()?.open).toBe(true));
  const thread = { type: "thread", environment: "env-1", thread: "thread:2" };
  post(thread, { origin: "http://127.0.0.1:39830" });
  post(thread, { origin: "null" });
  post(thread, { source: window });
  post(thread, { source: null });
  post({ ...thread, thread: "../settings" });
  post({ ...thread, environment: 1 });
  post({ type: "navigate", url: "https://example.com" });
  post("close");
  post(null);
  post({ type: "close" }, { source: window });
  expect(lab.openPath).not.toHaveBeenCalled();
  expect(dialog()?.open).toBe(true);

  post(thread);
  await vi.waitFor(() => expect(dialog()).toBeNull());
  expect(lab.openPath.mock.calls).toEqual([["/env-1/thread%3A2"]]);
});

it("stays open while the Lab quits and marks the window for the helper in Windows", async () => {
  await using _lab = await openLab();
  using close = vi.spyOn(window, "close").mockReturnValue();
  const title = document.title;
  await shortcut();
  await vi.waitFor(() => expect(dialog()?.open).toBe(true));
  expect(escape()).toBe(true);
  post({ type: "quitting" });
  expect(escape()).toBe(false);
  post({ type: "quit-cancelled" });
  expect(escape()).toBe(true);
  post({ type: "quitting" });
  post({ type: "quit", windowTag: "<script>" });
  expect(close).toHaveBeenCalledTimes(1);
  expect(document.title).toBe(title);
  const tag = "0123456789abcdef0123456789abcdef";
  post({ type: "quit", windowTag: tag });
  expect(document.title).toBe(`Boxa T3 ${tag}`);
  expect(escape()).toBe(false);
  expect(dialog()?.open).toBe(true);
  document.title = title;
  dialog()!.close();
});

it("is not there without the Lab's settings", async () => {
  await using _screen = await render(
    <>
      <BoxaProjectsButton />
      <BoxaProjects />
    </>,
  );
  await shortcut();
  expect(button()).toBeNull();
  expect(dialog()).toBeNull();
});
