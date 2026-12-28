// A picker double at the Lab's own bridge. It runs the real bridge.js of the Lab inside an empty
// frame and answers its HTTP calls, so `requests` holds what the Lab would really be asked.
import bridgeSource from "./bridge.js.txt?raw";

const APP_ORIGIN = "http://127.0.0.1:39830";
// The module keeps one connection per origin, so every double gets its own.
let nextPort = 39831;

export interface PickerProject {
  readonly id: string;
  readonly sleeping: boolean;
  readonly instances: ReadonlyArray<string>;
}
interface PickerRequest {
  readonly url: string;
  readonly body: Readonly<Record<string, unknown>>;
}
export type WakeReply = { readonly ready: true } | { readonly error: string };

let active: ReturnType<typeof startPicker> | null = null;

/** Stands in for `createPickerFrame`. The frame never loads anything. */
export function createPickerFrame(): HTMLIFrameElement {
  const frame = document.createElement("iframe");
  let source = "";
  Object.defineProperty(frame, "src", {
    get: () => source,
    set: (value: string) => {
      source = value;
    },
  });
  frame.addEventListener("load", () => active?.attach(frame, source), { once: true });
  return frame;
}

function startPicker(input: {
  readonly environment: string;
  readonly projects: ReadonlyArray<PickerProject>;
}) {
  const origin = `http://127.0.0.1:${nextPort++}`;
  let { projects } = input;
  let offline = false;
  let silent = false;
  let statusReady = Promise.resolve();
  let answer: (body: PickerRequest["body"]) => Promise<WakeReply> = async () => ({ ready: true });
  let answerTerminal: (body: PickerRequest["body"]) => Promise<WakeReply | undefined> = async () =>
    undefined;
  const requests: PickerRequest[] = [];

  const reply = (body: unknown, ok = true) => ({
    ok,
    status: ok ? 200 : 409,
    json: async () => body,
  });
  const fetchDouble = async (url: string, init: { readonly body: string }) => {
    const body = JSON.parse(init.body) as PickerRequest["body"];
    requests.push({ url, body });
    if (offline) throw new TypeError("Failed to fetch");
    if (url === "/sleep") {
      const answered = reply({ environment: input.environment, projects });
      await statusReady;
      return answered;
    }
    if (body.action === "terminal") {
      const asleep = projects.some(({ id, sleeping }) => id === body.project && sleeping);
      const told = await answerTerminal(body);
      if (!told && body.step === "check" && asleep) {
        return reply({ sleeping: true, name: body.project, compose: true });
      }
      if (told && "error" in told) return reply(told, false);
      if (body.step !== "start") return reply({ ready: true });
    }
    const result = await answer(body);
    if ("error" in result) return reply(result, false);
    projects = projects.map((project) =>
      project.id === body.project ? { ...project, sleeping: false } : project,
    );
    return reply(result);
  };

  return {
    origin,
    requests,
    wakes: () => requests.filter(({ url }) => url === "/wake").map(({ body }) => body),
    attach: (frame: HTMLIFrameElement, source: string) => {
      if (silent || source !== `${origin}/bridge`) return;
      const child = frame.contentWindow!;
      let receive: (event: unknown) => void = () => {};
      const parent = {
        postMessage: (data: unknown, target: string) => {
          if (target !== APP_ORIGIN) throw new Error(`Bridge answered ${target}`);
          window.dispatchEvent(new MessageEvent("message", { data, origin, source: child }));
        },
      };
      child.postMessage = ((data: unknown, target: string, ports: MessagePort[]) => {
        if (target !== origin) throw new Error(`App posted to ${target}`);
        receive({
          source: parent,
          origin: APP_ORIGIN,
          data: structuredClone(data),
          // Nothing answers from a frame that is gone.
          ports: ports.map((port) => ({
            postMessage: (answered: unknown) => frame.isConnected && port.postMessage(answered),
            close: () => port.close(),
          })),
        });
      }) as typeof child.postMessage;
      const self = {
        addEventListener: (_type: string, listener: typeof receive) => {
          receive = listener;
        },
      };
      new Function("window", "parent", "top", "localStorage", "fetch", bridgeSource)(
        self,
        parent,
        parent,
        { getItem: () => null },
        fetchDouble,
      );
    },
    /** The next wakes wait until `finish` is called. */
    holdWakes: () => {
      const held: Array<(result: WakeReply) => void> = [];
      answer = () => new Promise((resolve) => held.push(resolve));
      return {
        finish: (result: WakeReply = { ready: true }) => {
          for (const resolve of held.splice(0)) resolve(result);
        },
      };
    },
    /** The steps asked for a terminal. */
    terminals: () => requests.filter(({ url }) => url === "/control").map(({ body }) => body),
    /** Answers a step of a terminal instead of the usual reply, if it gives one. */
    onTerminal: (next: typeof answerTerminal) => {
      answerTerminal = next;
    },
    /** Status answers wait, holding what was true when they were asked. */
    holdStatus: () => {
      let release = () => {};
      statusReady = new Promise((resolve) => {
        release = resolve;
      });
      return release;
    },
    answerWakes: (result: WakeReply) => {
      answer = async () => result;
    },
    setProjects: (next: ReadonlyArray<PickerProject>) => {
      projects = next;
    },
    setOffline: (next: boolean) => {
      offline = next;
    },
    /** The frame never says it is ready. */
    setSilent: (next: boolean) => {
      silent = next;
    },
  };
}

export function installPicker(input: Parameters<typeof startPicker>[0]) {
  const picker = startPicker(input);
  active = picker;
  return {
    ...picker,
    [Symbol.dispose]: () => {
      active = null;
      for (const frame of document.querySelectorAll("iframe[title='Boxa Lab']")) frame.remove();
    },
  };
}

/** The Lab's settings for the module, pointed at a double. */
export const labSettings = (origin: string, hostComposerMode = "auto") => ({
  send: { picker: origin, boxaRuntimeMode: "full-access", hostComposerMode },
});

/** Adds the tag the Lab would write into the page. */
export function installLabTag(content: unknown): Disposable {
  const tag = document.createElement("meta");
  tag.name = "boxa-lab";
  tag.content = typeof content === "string" ? content : JSON.stringify(content);
  document.head.append(tag);
  return { [Symbol.dispose]: () => tag.remove() };
}

/** Lets every message already posted between the page and the frame arrive. */
export async function drainMessages(): Promise<void> {
  for (let turn = 0; turn < 20; turn++) {
    await new Promise<void>((resolve) => {
      const { port1, port2 } = new MessageChannel();
      port1.onmessage = () => resolve();
      port2.postMessage(null);
    });
  }
}
