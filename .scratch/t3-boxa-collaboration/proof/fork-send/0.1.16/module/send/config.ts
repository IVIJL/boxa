export interface BoxaSendConfig {
  /** Origin of the Boxa picker. Null when the Lab enabled the module but its settings are broken. */
  readonly picker: string | null;
  /** Full Access is the default for a registered Boxa. */
  readonly boxaFullAccess: boolean;
  /** Auto is the default for HOST in a registered Project. */
  readonly hostAuto: boolean;
}

const BROKEN: BoxaSendConfig = { picker: null, boxaFullAccess: false, hostAuto: false };

function loopbackOrigin(value: unknown): string | null {
  return typeof value === "string" && /^http:\/\/127\.0\.0\.1:\d{2,5}$/.test(value) ? value : null;
}

export function parseBoxaSendConfig(content: string | null): BoxaSendConfig | null {
  if (content === null) return null;
  let lab: unknown;
  try {
    lab = JSON.parse(content);
  } catch {
    return BROKEN;
  }
  if (typeof lab !== "object" || lab === null) return BROKEN;
  if (!("send" in lab)) return null;
  const { send } = lab;
  if (typeof send !== "object" || send === null) return BROKEN;
  const options = send as Readonly<Record<string, unknown>>;
  return {
    picker: loopbackOrigin(options.picker),
    boxaFullAccess: options.boxaRuntimeMode === "full-access",
    hostAuto: options.hostComposerMode === "auto",
  };
}

let last: { readonly content: string | null; readonly config: BoxaSendConfig | null } | undefined;

/**
 * Null, and T3 stays as it is, unless the page carries
 * `<meta name="boxa-lab" content='{"send":{...}}'>`. A tag that asks for the module but cannot be
 * read keeps it on without a picker, so a send to a Boxa stops instead of going out unchecked.
 */
export function readBoxaSendConfig(): BoxaSendConfig | null {
  const content = document.querySelector('meta[name="boxa-lab"]')?.getAttribute("content") ?? null;
  if (last?.content !== content) last = { content, config: parseBoxaSendConfig(content) };
  return last.config;
}
