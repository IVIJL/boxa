// Whether a shell takes input yet. T3 reports an open terminal before `docker exec` and .zshrc ran.
import type { TerminalBufferState, TerminalSessionSnapshot } from "./t3";

const PROMPT_MS = 15_000;

/**
 * zsh turns bracketed paste on when its line editor takes input, and off for a command. An old prompt
 * replayed by T3 is followed by a reset of several modes at once.
 */
export function atPrompt(output: string): boolean {
  let on = false;
  for (const [, modes, set] of output.matchAll(/\x1b\[\?([0-9;]+)([hl])/g)) {
    if (modes!.split(";").includes("2004")) on = set === "h";
  }
  return on;
}

type Shell = Pick<TerminalBufferState, "pid" | "sessionGeneration" | "status" | "output">;

/** Waits for the prompt of exactly this shell. Its output stays in the page. */
export function waitForPrompt(
  shell: Pick<TerminalSessionSnapshot, "pid" | "status" | "sessionGeneration" | "history">,
  observe: (listener: (now: Shell | null) => void) => () => void,
): Promise<"ready" | "ended" | "slow"> {
  if (shell.pid === null || shell.status !== "running") return Promise.resolve("ended");
  if (atPrompt(shell.history)) return Promise.resolve("ready");
  const { promise, resolve } = Promise.withResolvers<"ready" | "ended" | "slow">();
  const timeout = setTimeout(() => resolve("slow"), PROMPT_MS);
  const stop = observe((now) => {
    if (
      now?.pid !== shell.pid ||
      now.status !== "running" ||
      now.sessionGeneration !== (shell.sessionGeneration ?? null)
    ) {
      resolve("ended");
    } else if (atPrompt(now.output.chunks.map(({ data }) => data).join(""))) {
      resolve("ready");
    }
  });
  return promise.finally(() => {
    clearTimeout(timeout);
    stop();
  });
}
