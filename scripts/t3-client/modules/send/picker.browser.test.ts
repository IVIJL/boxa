// oxlint-disable t3code/no-mock-soup-in-tests -- Only the frame is fake. It runs the Lab's own bridge.js.
import { expect, it, vi } from "vite-plus/test";

import { fakeTimers } from "../../../test/render";
import { createPicker } from "./picker";
import { drainMessages, installPicker } from "./testing/picker";

vi.mock("./frame", () => import("./testing/picker"));

const TARGET = {
  environment: "env",
  project: "project",
  instance: "codex-p0123456789abcdef0123",
  model: "gpt-5.4",
};
const PROJECT = { id: "project", sleeping: true, instances: [TARGET.instance] };

function open() {
  using stack = new DisposableStack();
  stack.use(fakeTimers());
  const double = stack.use(installPicker({ environment: "env", projects: [PROJECT] }));
  const picker = createPicker(double.origin);
  const owned = stack.move();
  return { double, picker, [Symbol.dispose]: () => owned.dispose() };
}
/** Settles as "waiting" if the promise is still open after the message queue has drained. */
async function state(promise: Promise<unknown>) {
  let result = "waiting";
  void promise.then(
    () => (result = "done"),
    (error: Error) => (result = error.message),
  );
  await drainMessages();
  return result;
}

it("opens one hidden frame and sends the four fields of a wake", async () => {
  using lab = open();
  const { double, picker } = lab;
  await picker.wake(TARGET);
  await picker.wake(TARGET);
  expect(double.wakes()).toEqual([TARGET, TARGET]);
  expect(document.querySelectorAll("iframe[title='Boxa picker']")).toHaveLength(1);
});

it("gives up on a frame that never answers and opens a new one next time", async () => {
  using lab = open();
  const { double, picker } = lab;
  double.setSilent(true);
  const first = picker.wake(TARGET);
  expect(await state(first)).toBe("waiting");
  vi.advanceTimersByTime(6_000);
  expect(await state(first)).toMatch(/picker is not available/);
  expect(document.querySelector("iframe[title='Boxa picker']")).toBeNull();
  double.setSilent(false);
  await picker.wake(TARGET);
  expect(double.wakes()).toHaveLength(1);
});

it("tells which sleeping Boxa a send is starting, also when it fails", async () => {
  using lab = open();
  const { double, picker } = lab;
  const unsubscribe = picker.subscribe(() => {});
  await drainMessages();
  const held = double.holdWakes();
  for (const result of [{ error: "It failed." }, { ready: true }] as const) {
    const wake = picker.wake(TARGET).catch(() => {});
    await drainMessages();
    expect(picker.snapshot()).toMatchObject({ starting: "project", projects: [PROJECT] });
    held.finish(result);
    await wake;
    expect(picker.snapshot().starting).toBeUndefined();
  }
  const wake = picker.wake(TARGET);
  await drainMessages();
  expect(picker.snapshot().starting).toBeUndefined();
  held.finish();
  await wake;
  unsubscribe();
});

it("drops the answer of a wake that ran out of time", async () => {
  using lab = open();
  const { double, picker } = lab;
  const held = double.holdWakes();
  const late = picker.wake(TARGET);
  expect(await state(late)).toBe("waiting");
  vi.advanceTimersByTime(180_000);
  expect(await state(late)).toMatch(/did not answer in time/);
  held.finish();
  expect(await state(late)).toMatch(/did not answer in time/);
  expect(double.wakes()).toHaveLength(1);
  double.answerWakes({ ready: true });
  await picker.wake(TARGET);
  expect(double.wakes()).toHaveLength(2);
});

it("finishes a wake although an older status poll ran out of time", async () => {
  using lab = open();
  const { double, picker } = lab;
  double.holdStatus();
  const unsubscribe = picker.subscribe(() => {});
  await drainMessages();
  const held = double.holdWakes();
  const wake = picker.wake(TARGET);
  expect(await state(wake)).toBe("waiting");
  vi.advanceTimersByTime(15_000);
  held.finish();
  expect(await state(wake)).toBe("done");
  unsubscribe();
});

it("passes on the picker's own reason", async () => {
  using lab = open();
  const { double, picker } = lab;
  double.answerWakes({ error: "The route changed." });
  await expect(picker.wake(TARGET)).rejects.toThrow("The route changed.");
});

it("trusts a ready message only from its own frame and origin", async () => {
  using lab = open();
  const { double, picker } = lab;
  double.setSilent(true);
  const wake = picker.wake(TARGET);
  await state(wake);
  const frame = document.querySelector<HTMLIFrameElement>("iframe[title='Boxa picker']")!;
  const data = "boxa.bridge.ready";
  const announce = (init: MessageEventInit) =>
    window.dispatchEvent(new MessageEvent("message", { data, ...init }));
  announce({ origin: "http://127.0.0.1:1", source: frame.contentWindow });
  announce({ origin: double.origin, source: window });
  expect(await state(wake)).toBe("waiting");
  vi.advanceTimersByTime(6_000);
  expect(await state(wake)).toMatch(/not available/);
});

it("polls only while someone listens and never lets an old poll undo a wake", async () => {
  using lab = open();
  const { double, picker } = lab;
  const listener = vi.fn();
  const unsubscribe = picker.subscribe(listener);
  await drainMessages();
  expect(picker.snapshot().projects).toEqual([PROJECT]);
  const releaseStatus = double.holdStatus();
  window.dispatchEvent(new Event("focus"));
  await drainMessages();
  await picker.wake(TARGET);
  expect(picker.snapshot().projects).toEqual([{ ...PROJECT, sleeping: false }]);
  releaseStatus();
  await drainMessages();
  expect(picker.snapshot().projects).toEqual([{ ...PROJECT, sleeping: false }]);
  unsubscribe();
  const asked = double.requests.length;
  vi.advanceTimersByTime(60_000);
  await drainMessages();
  expect(double.requests).toHaveLength(asked);
});

it("confirms a registered Project and reports one that is gone", async () => {
  using lab = open();
  const { double, picker } = lab;
  await picker.confirmProject("env", "project");
  await expect(picker.confirmProject("env-2", "project")).rejects.toThrow("no longer registered");
  double.setProjects([]);
  await expect(picker.confirmProject("env", "project")).rejects.toThrow("no longer registered");
  expect(double.wakes()).toEqual([]);
});

it("refuses at once when the Lab's tag names no picker", async () => {
  const picker = createPicker(null);
  await expect(picker.wake(TARGET)).rejects.toThrow("picker is not available");
});

/** Whether each status request asked for a preparation. */
const flags = ({ double }: ReturnType<typeof open>) =>
  double.requests.flatMap(({ url, body }) => (url === "/sleep" ? [body.preheat === true] : []));
const type = () =>
  document.body.dispatchEvent(new InputEvent("input", { data: "x", bubbles: true }));
/** Time in steps of the poll, so that every poll gets its answer. */
async function pass(seconds: number, each = () => {}) {
  for (let left = seconds; left > 0; left -= 10) {
    each();
    vi.advanceTimersByTime(10_000);
    await drainMessages();
  }
}

it("asks for a preparation on opening and then every 40 seconds while the page is used", async () => {
  using lab = open();
  const unsubscribe = lab.picker.subscribe(() => {});
  await drainMessages();
  expect(flags(lab)).toEqual([true]);
  type();
  type();
  await drainMessages();
  expect(flags(lab)).toEqual([true]);
  await pass(80, type);
  expect(flags(lab)).toEqual([true, false, false, false, true, false, false, false, true]);
  // Left alone, it keeps asking for the state only. The last use was ten seconds ago.
  await pass(200);
  expect(flags(lab).slice(9).filter(Boolean)).toHaveLength(1);
  // The first key after a pause does not wait for the next poll.
  const asked = lab.double.requests.length;
  type();
  await drainMessages();
  expect(lab.double.requests.slice(asked)).toEqual([{ url: "/sleep", body: { preheat: true } }]);
  expect(lab.double.wakes()).toEqual([]);
  unsubscribe();
  await pass(40);
  type();
  await drainMessages();
  expect(lab.double.requests).toHaveLength(asked + 1);
});

it("shares the last preparation with other tabs and asks nothing while hidden", async () => {
  using lab = open();
  const { double } = lab;
  const others = [lab.picker, createPicker(double.origin), createPicker(double.origin)];
  const stop = others.map((picker) => picker.subscribe(() => {}));
  await drainMessages();
  expect(flags(lab).toSorted()).toEqual([false, false, true]);
  await pass(60, type);
  expect(flags(lab).filter(Boolean)).toHaveLength(2);
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  const asked = double.requests.length;
  await pass(60, type);
  expect(double.requests).toHaveLength(asked);
  hidden.mockRestore();
  document.dispatchEvent(new Event("visibilitychange"));
  await drainMessages();
  expect(flags(lab).slice(asked).filter(Boolean)).toHaveLength(1);
  for (const each of stop) each();
});

it("asks again after a picker that did not answer, at most every five seconds", async () => {
  using lab = open();
  const { double, picker } = lab;
  double.setOffline(true);
  const unsubscribe = picker.subscribe(() => {});
  await drainMessages();
  type();
  await drainMessages();
  expect(flags(lab)).toEqual([true]);
  vi.advanceTimersByTime(5_000);
  type();
  await drainMessages();
  expect(flags(lab)).toEqual([true, true]);
  double.setOffline(false);
  await pass(10);
  expect(flags(lab)).toEqual([true, true, true]);
  await pass(30, type);
  expect(flags(lab)).toEqual([true, true, true, false, false, false]);
  unsubscribe();
});

it("does not wait for a preparation and keeps working without storage", async () => {
  using lab = open();
  const { double, picker } = lab;
  const blocked = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new DOMException("blocked");
  });
  const release = double.holdStatus();
  const unsubscribe = picker.subscribe(() => {});
  await drainMessages();
  await picker.wake(TARGET);
  expect(double.wakes()).toEqual([TARGET]);
  release();
  await drainMessages();
  await pass(30, type);
  expect(flags(lab).filter(Boolean)).toHaveLength(1);
  blocked.mockRestore();
  unsubscribe();
});
