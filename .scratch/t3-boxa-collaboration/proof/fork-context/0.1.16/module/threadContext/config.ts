export interface BoxaThreadContextConfig {
  /** Tokens shown as a full bar. 0 keeps the model's own window. */
  readonly displayLimit: number;
}

const DEFAULT_DISPLAY_LIMIT = 400_000;
const MAX_DISPLAY_LIMIT = 10_000_000;

/** Off (null) unless the page carries `<meta name="boxa-lab" content='{...}'>` with a valid limit. */
export function readBoxaConfig(root: ParentNode = document): BoxaThreadContextConfig | null {
  const content = root.querySelector('meta[name="boxa-lab"]')?.getAttribute("content");
  if (content == null) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(content);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return null;
  const { claudeContextDisplayLimit: limit = DEFAULT_DISPLAY_LIMIT } = parsed as {
    readonly claudeContextDisplayLimit?: unknown;
  };
  return typeof limit === "number" &&
    Number.isInteger(limit) &&
    limit >= 0 &&
    limit <= MAX_DISPLAY_LIMIT
    ? { displayLimit: limit }
    : null;
}
