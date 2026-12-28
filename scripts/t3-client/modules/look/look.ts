const SETTINGS_KEY = "t3code:client-settings:v1";
/** Shared with the compiled Lab, so a switch between the clients does not start the look again. */
const MARKER_KEY = "boxa.lab.appearance.v1";

type Fields = Readonly<Record<string, unknown>>;
const isFields = (value: unknown): value is Fields =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** T3's settings for the look the Lab preferences ask for. Null without all of them. */
function readLook(content: string | null) {
  const lab: unknown = JSON.parse(content ?? "null");
  if (!isFields(lab) || !isFields(lab.look)) return null;
  const { keepComposerContext, showRemaining, showBranch, showUsageLimits, showContextWindow } =
    lab.look;
  const all = [keepComposerContext, showRemaining, showBranch, showUsageLimits, showContextWindow];
  if (!all.every((value) => typeof value === "boolean")) return null;
  // In the order of the compiled Lab, which compares the marker as text.
  return {
    persistComposerContextStrip: keepComposerContext,
    usageLimitsShowUsed: !showRemaining,
    threadDetailsItems: { branch: showBranch, usage: showUsageLimits, context: showContextWindow },
  };
}

/**
 * Writes the configured look into T3's settings, once per configuration. What the user changes in
 * T3 afterwards is theirs. Storage that is unavailable or cannot be read stays as it is.
 */
export function seedLook(content: string | null, storage: () => Storage): void {
  try {
    const look = readLook(content);
    if (!look) return;
    const version = JSON.stringify(look);
    const raw = storage().getItem(SETTINGS_KEY);
    if (raw && storage().getItem(MARKER_KEY) === version) return;
    const current: unknown = JSON.parse(raw ?? "{}");
    if (!isFields(current)) return;
    const items = isFields(current.threadDetailsItems) ? current.threadDetailsItems : {};
    const threadDetailsItems = { ...items, ...look.threadDetailsItems };
    storage().setItem(SETTINGS_KEY, JSON.stringify({ ...current, ...look, threadDetailsItems }));
    storage().setItem(MARKER_KEY, version);
  } catch {
    // T3 starts with its own look.
  }
}
