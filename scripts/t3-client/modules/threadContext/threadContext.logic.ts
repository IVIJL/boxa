import { expiredAgo, JUST_EXPIRED, LOCALE, timeLeft } from "./texts";

/** The fields Boxa reads from T3's snapshot. Everything else passes through untouched. */
export interface UsageSnapshot {
  readonly usedTokens: number;
  readonly maxTokens?: number | null;
  readonly usedPercentage: number | null;
  readonly updatedAt: string;
}

/** The provider's latest report, which alone carries the prompt cache lifetime. */
export interface LiveTokenUsage {
  readonly updatedAt: string;
  readonly promptCacheTtlMs?: number | undefined;
  readonly promptCacheExpiresAt?: string | undefined;
}

export interface PromptCache {
  readonly expiresAt: number;
  readonly source: "expiry" | "ttl" | "assumed";
}

export type ContextTone = "success" | "warning" | "error";

const WARNING_TOKENS = 150_000;
const ERROR_PERCENT = 80;
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

// Claude inside a Boxa (`-p<project hash>`, the older `-b`), on HOST WSL, or T3's own instance.
const CLAUDE_INSTANCE = /^claudeAgent(?:-host|-b|-p[a-f0-9]{20})?$/;

export function isBoxaClaude(instanceId: string | null): boolean {
  return instanceId !== null && CLAUDE_INSTANCE.test(instanceId);
}

/** Rescales the bar to `limit`. The token count and compaction threshold stay the provider's. */
export function scaleUsage<T extends UsageSnapshot>(
  usage: T,
  limit: number,
): {
  readonly usage: T & { readonly maxTokens: number };
  readonly tone: ContextTone;
  readonly modelWindow: number | null;
} {
  const modelWindow = usage.maxTokens != null && usage.maxTokens > 0 ? usage.maxTokens : null;
  const maxTokens = Math.min(limit, modelWindow ?? limit);
  const percent = (100 * usage.usedTokens) / maxTokens;
  return {
    usage: { ...usage, maxTokens, usedPercentage: Math.min(100, Math.floor(percent)) },
    tone:
      percent >= ERROR_PERCENT
        ? "error"
        : usage.usedTokens >= WARNING_TOKENS
          ? "warning"
          : "success",
    modelWindow,
  };
}

export function promptCacheOf(
  usage: UsageSnapshot,
  live: LiveTokenUsage | null | undefined,
): PromptCache | null {
  const reportedAt = Date.parse(usage.updatedAt);
  if (!Number.isFinite(reportedAt) || usage.usedTokens <= 0) return null;
  // Right after a thread switch or a compaction the live report can describe another snapshot.
  const current = live && Date.parse(live.updatedAt) === reportedAt ? live : null;
  const expiresAt = Date.parse(current?.promptCacheExpiresAt ?? "");
  if (Number.isFinite(expiresAt)) return { expiresAt, source: "expiry" };
  const ttl = current?.promptCacheTtlMs;
  if (ttl === 5 * MINUTE || ttl === HOUR) return { expiresAt: reportedAt + ttl, source: "ttl" };
  return { expiresAt: reportedAt + HOUR, source: "assumed" };
}

export function describePromptCache(
  cache: PromptCache,
  now: number,
): { readonly text: string; readonly tone: ContextTone } {
  const left = cache.expiresAt - now;
  if (left > 0) {
    const until = new Date(cache.expiresAt).toLocaleTimeString(LOCALE, {
      hour: "2-digit",
      minute: "2-digit",
    });
    return {
      text: timeLeft(Math.ceil(left / MINUTE), until),
      tone: left <= 10 * MINUTE ? "warning" : "success",
    };
  }
  const minutes = Math.floor(-left / MINUTE);
  return { text: minutes === 0 ? JUST_EXPIRED : expiredAgo(minutes), tone: "error" };
}
