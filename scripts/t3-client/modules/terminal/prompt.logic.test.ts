import { expect, it, vi } from "vite-plus/test";

import { atPrompt, waitForPrompt } from "./prompt";

const ON = "\x1b[?2004h";
const shell = { pid: 123, status: "running", sessionGeneration: "gen", history: "" } as const;
type Listener = Parameters<Parameters<typeof waitForPrompt>[1]>[0];
type Now = NonNullable<Parameters<Listener>[0]>;

function start(history = "") {
  let listener!: Listener;
  const stop = vi.fn();
  const state = waitForPrompt({ ...shell, history }, (next) => {
    listener = next;
    return stop;
  });
  const print = (chunks: string[], change: Partial<Now> = {}) =>
    listener({
      ...shell,
      output: { chunks: chunks.map((data) => ({ data })) } as unknown as Now["output"],
      ...change,
    });
  return { state, print, stop, lose: () => listener(null) };
}

it.each([
  ["", false],
  ["profile loaded\r\n", false],
  [ON, true],
  [`${ON}\x1b[?2004l`, false],
  [`${ON}\x1b[?1;1049;2004l`, false],
  [`${ON}ls\x1b[?2004l\r\nfile\r\n\x1b[?25;2004h`, true],
  ["\x1b[?12004h", false],
])("reads the prompt out of %j", (output, ready) => expect(atPrompt(output)).toBe(ready));

it("waits for the prompt of a slow shell, also when it arrives in pieces", async () => {
  const { state, print, stop } = start(`${ON}\x1b[?1;1049;2004l`);
  const settled = vi.fn();
  void state.then(settled);
  print(["profile loaded\r\n"]);
  await Promise.resolve();
  expect(settled).not.toHaveBeenCalled();
  print(["\x1b[?20", "04h"]);
  expect(await state).toBe("ready");
  expect(stop).toHaveBeenCalledTimes(1);
});

it("does not wait for a shell that is at its prompt or has ended", async () => {
  const observe = vi.fn();
  expect(await waitForPrompt({ ...shell, history: ON }, observe)).toBe("ready");
  expect(await waitForPrompt({ ...shell, status: "exited", history: ON }, observe)).toBe("ended");
  expect(await waitForPrompt({ ...shell, pid: null, history: ON }, observe)).toBe("ended");
  expect(observe).not.toHaveBeenCalled();
});

it.each<Partial<Now>>([{ pid: 456 }, { status: "exited" }, { sessionGeneration: "other" }])(
  "never takes the prompt of another shell for this one: %j",
  async (change) => {
    const { state, print, stop } = start();
    print([ON], change);
    expect(await state).toBe("ended");
    expect(stop).toHaveBeenCalledTimes(1);
  },
);

it("gives up when T3 cannot tell or the prompt never comes", async () => {
  const lost = start();
  lost.lose();
  expect(await lost.state).toBe("ended");
  vi.useFakeTimers();
  const { state, stop } = start();
  vi.advanceTimersByTime(15_000);
  vi.useRealTimers();
  expect(await state).toBe("slow");
  expect(stop).toHaveBeenCalledTimes(1);
});
