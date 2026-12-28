import type { BoxaSendConfig } from "./config";
import type { RuntimeMode } from "./t3";

export const SUPERVISED: RuntimeMode = "approval-required";
const FROM_LOWEST: ReadonlyArray<RuntimeMode> = [
  SUPERVISED,
  "auto-accept-edits",
  "auto",
  "full-access",
];

/** What one send is aimed at. A permission choice never applies outside its scope. */
export interface SendScope {
  readonly environment: string;
  readonly project: string | null;
  /** T3's thread key, which a draft keeps when it becomes a thread. */
  readonly thread: string;
  readonly instance: string | null;
}

export interface PickerSnapshot {
  readonly environment: string | null;
  readonly projects: ReadonlyArray<{
    readonly id: string;
    readonly sleeping: boolean;
    readonly instances: ReadonlyArray<string>;
  }>;
  /** The Project whose Boxa a send of this page is starting. */
  readonly starting?: string | undefined;
}

export const scopeKey = (scope: SendScope): string =>
  JSON.stringify([scope.environment, scope.project, scope.thread, scope.instance]);

/** The Lab names its instances. Anything else belongs to T3 alone. */
export function instanceKind(instance: string | null): "boxa" | "host" | "other" {
  if (instance === null) return "other";
  if (/^(?:codex|claudeAgent)-p[a-f0-9]{20}$/.test(instance)) return "boxa";
  return /^(?:codex|claudeAgent)-host$/.test(instance) ? "host" : "other";
}

export function registeredProject(
  snapshot: PickerSnapshot,
  environment: string,
  project: string | null,
) {
  if (snapshot.environment !== environment) return undefined;
  return snapshot.projects.find((candidate) => candidate.id === project);
}

type Target = Pick<SendScope, "environment" | "project" | "instance">;

function boxaHasFullAccess(config: BoxaSendConfig, snapshot: PickerSnapshot, target: Target) {
  return (
    config.boxaFullAccess &&
    target.instance !== null &&
    registeredProject(snapshot, target.environment, target.project)?.instances.includes(
      target.instance,
    ) === true
  );
}

/**
 * The modes a Lab instance may be offered, out of what its provider supports. As in T3, a provider
 * that reports none supports all of them.
 */
export function allowedModes(
  config: BoxaSendConfig,
  snapshot: PickerSnapshot,
  target: Target,
  supported: ReadonlyArray<RuntimeMode> | undefined,
): ReadonlyArray<RuntimeMode> {
  const provided = supported?.length ? supported : FROM_LOWEST;
  const ceiling: ReadonlyArray<RuntimeMode> =
    instanceKind(target.instance) === "host"
      ? [SUPERVISED, "auto"]
      : boxaHasFullAccess(config, snapshot, target)
        ? FROM_LOWEST
        : [SUPERVISED];
  const modes = ceiling.filter((mode) => provided.includes(mode));
  return modes.length > 0 ? modes : [SUPERVISED];
}

/** The mode before the user chooses one. */
export function defaultMode(
  config: BoxaSendConfig,
  snapshot: PickerSnapshot,
  target: Target,
): RuntimeMode {
  if (instanceKind(target.instance) === "host") {
    return config.hostAuto &&
      registeredProject(snapshot, target.environment, target.project) !== undefined
      ? "auto"
      : SUPERVISED;
  }
  return boxaHasFullAccess(config, snapshot, target) ? "full-access" : SUPERVISED;
}

export const isLower = (mode: RuntimeMode, than: RuntimeMode): boolean =>
  FROM_LOWEST.indexOf(mode) < FROM_LOWEST.indexOf(than);

/** Null stands for a place that knows of no choice. */
export const lowestOf = (modes: ReadonlyArray<RuntimeMode | null>): RuntimeMode | null =>
  FROM_LOWEST.find((mode) => modes.includes(mode)) ?? null;

/**
 * A saved choice only narrows the default. Nothing saved can raise it, only a grant from this page
 * can, and only on HOST.
 */
export function resolveMode(input: {
  readonly fallback: RuntimeMode;
  readonly saved: RuntimeMode | null;
  readonly autoGranted: boolean;
  readonly allowed: ReadonlyArray<RuntimeMode>;
}): RuntimeMode {
  const { fallback, saved, autoGranted, allowed } = input;
  const ceiling = autoGranted ? "auto" : fallback;
  const wanted = saved !== null && isLower(saved, ceiling) ? saved : ceiling;
  return allowed.includes(wanted) ? wanted : SUPERVISED;
}
