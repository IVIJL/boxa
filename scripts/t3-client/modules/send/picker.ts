import { createPickerFrame } from "./frame";
import { registeredProject, type PickerSnapshot } from "./policy";

export interface WakeTarget {
  readonly environment: string;
  readonly project: string;
  readonly instance: string;
  readonly model: string;
}

export interface Picker {
  readonly subscribe: (listener: () => void) => () => void;
  readonly snapshot: () => PickerSnapshot;
  /** Resolves once the picker has verified the route, started the Boxa and checked its agent. */
  readonly wake: (target: WakeTarget) => Promise<void>;
  /** Asks again whether the Project is registered. Starts nothing. */
  readonly confirmProject: (environment: string, project: string) => Promise<void>;
}

const EMPTY: PickerSnapshot = { environment: null, projects: [] };
const HANDSHAKE_MS = 6_000;
const STATUS_MS = 15_000;
const WAKE_MS = 180_000;
const POLL_MS = 10_000;
// What the picker prepares is good for a minute, and it ignores a repeated wish for five seconds.
const PREHEAT_MS = 40_000;
const PREHEAT_AGAIN_MS = 5_000;
const IN_USE_MS = 60_000;
const OFFLINE = "Boxa's picker is not available. Open the Lab from its shortcut and send again.";

type Reply = Readonly<Record<string, unknown>>;

function readSnapshot(reply: Reply): PickerSnapshot {
  const { environment, projects } = reply;
  if (typeof environment !== "string" || !Array.isArray(projects)) throw new Error(OFFLINE);
  return {
    environment,
    projects: projects.flatMap((project: Reply) =>
      typeof project?.id === "string" && Array.isArray(project.instances)
        ? [
            {
              id: project.id,
              sleeping: project.sleeping === true,
              instances: project.instances.filter((id) => typeof id === "string"),
            },
          ]
        : [],
    ),
  };
}

/**
 * When to ask the picker to look up the models of the running Boxes, so that a send finds them known.
 * The wish is a mere flag. It says nothing about the input or the target, and it never starts a Boxa.
 * All tabs of the browser share the time of the last one.
 */
function createPreheat(origin: string | null) {
  const key = `boxa.preheat:${origin}`;
  let own = 0;
  let used = Date.now();
  // Until the picker answers this page, it may have been started after the last wish.
  let answered = false;
  const last = () => {
    try {
      return Math.max(own, Number(localStorage.getItem(key)) || 0);
    } catch {
      return own;
    }
  };
  const isDue = () => {
    const now = Date.now();
    // A time in the future is left from a clock that was set back.
    const passed = Math.abs(now - last());
    return now - used < IN_USE_MS && passed >= (answered ? PREHEAT_MS : PREHEAT_AGAIN_MS);
  };
  return {
    isDue,
    use: () => {
      used = Date.now();
    },
    /** Whether the status request that goes out now carries the flag. */
    take: () => {
      if (!isDue()) return false;
      own = Date.now();
      try {
        localStorage.setItem(key, String(own));
      } catch {
        // Without storage only this tab knows.
      }
      return true;
    },
    finish: (ok: boolean) => {
      answered = ok;
    },
  };
}

/** Talks to the picker through a hidden frame on its own origin, which holds the session. */
export function createPicker(origin: string | null): Picker {
  let bridge: Promise<HTMLIFrameElement> | null = null;
  let current = EMPTY;
  let checks = 0;
  let waiting = 0;
  // Raised by every check, so a poll that started before it cannot overwrite its result.
  let epoch = 0;
  let polling = false;
  let timer: ReturnType<typeof setInterval> | undefined;
  const listeners = new Set<() => void>();
  const preheat = createPreheat(origin);

  function connect(): Promise<HTMLIFrameElement> {
    bridge ??= new Promise<HTMLIFrameElement>((resolve, reject) => {
      if (origin === null) throw new Error(OFFLINE);
      const frame = createPickerFrame();
      frame.hidden = true;
      frame.title = "Boxa picker";
      frame.referrerPolicy = "no-referrer";
      const finish = () => {
        clearTimeout(timeout);
        window.removeEventListener("message", onMessage);
      };
      const onMessage = (event: MessageEvent) => {
        if (
          event.origin !== origin ||
          event.source !== frame.contentWindow ||
          event.data !== "boxa.bridge.ready"
        ) {
          return;
        }
        finish();
        resolve(frame);
      };
      const timeout = setTimeout(() => {
        finish();
        frame.remove();
        reject(new Error(OFFLINE));
      }, HANDSHAKE_MS);
      window.addEventListener("message", onMessage);
      frame.src = `${origin}/bridge`;
      document.body.append(frame);
    }).catch((error: unknown) => {
      bridge = null;
      throw error;
    });
    return bridge;
  }

  async function request(message: Reply, timeoutMs: number): Promise<Reply> {
    const frame = await connect();
    return new Promise((resolve, reject) => {
      const { port1, port2 } = new MessageChannel();
      waiting += 1;
      const timeout = setTimeout(() => {
        // Closing the port drops a late reply.
        port1.close();
        waiting -= 1;
        // A status that got no answer must not take the frame from a wake still running in it.
        if (waiting === 0) {
          frame.remove();
          bridge = null;
        }
        reject(new Error("Boxa did not answer in time. Check it in Projects, then send again."));
      }, timeoutMs);
      port1.onmessage = ({ data }: MessageEvent<Reply | null>) => {
        clearTimeout(timeout);
        port1.close();
        waiting -= 1;
        if (data && !data.error) resolve(data);
        else reject(new Error(typeof data?.error === "string" ? data.error : OFFLINE));
      };
      frame.contentWindow!.postMessage(message, origin!, [port2]);
    });
  }

  function publish(next: PickerSnapshot): void {
    if (JSON.stringify(next) === JSON.stringify(current)) return;
    current = next;
    for (const listener of listeners) listener();
  }

  async function refresh(): Promise<void> {
    if (polling || checks > 0 || document.hidden || listeners.size === 0) return;
    polling = true;
    const started = epoch;
    // Without the frame no flag goes out, so it is decided only now.
    const next = await connect()
      .then(() => request({ action: "sleep", preheat: preheat.take() }, STATUS_MS))
      .then(readSnapshot)
      .catch(() => EMPTY);
    preheat.finish(next !== EMPTY);
    polling = false;
    if (started === epoch) publish(next);
  }
  const refreshSoon = () => void refresh();
  const onReturn = () => {
    preheat.use();
    refreshSoon();
  };
  const onInput = () => {
    preheat.use();
    if (preheat.isDue()) refreshSoon();
  };

  async function check<Result>(run: () => Promise<Result>): Promise<Result> {
    checks += 1;
    epoch += 1;
    try {
      return await run();
    } finally {
      checks -= 1;
      refreshSoon();
    }
  }

  return {
    subscribe: (listener) => {
      listeners.add(listener);
      if (listeners.size === 1) {
        timer = setInterval(refreshSoon, POLL_MS);
        window.addEventListener("focus", onReturn);
        document.addEventListener("visibilitychange", onReturn);
        document.addEventListener("input", onInput, { passive: true });
      }
      refreshSoon();
      return () => {
        listeners.delete(listener);
        if (listeners.size > 0) return;
        clearInterval(timer);
        window.removeEventListener("focus", onReturn);
        document.removeEventListener("visibilitychange", onReturn);
        document.removeEventListener("input", onInput);
      };
    },
    snapshot: () => current,
    wake: ({ environment, project, instance, model }) =>
      check(async () => {
        if (registeredProject(current, environment, project)?.sleeping) {
          publish({ ...current, starting: project });
        }
        try {
          const reply = await request(
            { action: "wake", environment, project, instance, model },
            WAKE_MS,
          );
          if (reply.ready !== true) throw new Error(OFFLINE);
        } finally {
          publish({ ...current, starting: undefined });
        }
        if (current.environment !== environment) return;
        publish({
          ...current,
          projects: current.projects.map((entry) =>
            entry.id === project ? { ...entry, sleeping: false } : entry,
          ),
        });
      }),
    confirmProject: (environment, project) =>
      check(async () => {
        const next = readSnapshot(await request({ action: "sleep" }, STATUS_MS));
        if (!registeredProject(next, environment, project)) {
          publish(next);
          throw new Error("This Project is no longer registered in Boxa. Check it in Projects.");
        }
      }),
  };
}

const pickers = new Map<string | null, Picker>();

export function pickerAt(origin: string | null): Picker {
  let picker = pickers.get(origin);
  if (!picker) pickers.set(origin, (picker = createPicker(origin)));
  return picker;
}
