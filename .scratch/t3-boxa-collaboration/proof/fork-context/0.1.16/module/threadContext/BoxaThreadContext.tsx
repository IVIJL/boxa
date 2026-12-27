// oxlint-disable t3code/no-untranslated-copy -- Boxa copy is English only and stays out of T3's catalogs.
import type { ContextWindowSnapshot } from "@t3tools/client-runtime/state/context-window";
import { useEffect, useState } from "react";

import { ThreadDetailsContext, UsageRow } from "../../components/chat/ThreadDetailsUsage";
import { useFormattingLocale } from "../../i18n/I18nProvider";
import { formatContextWindowTokens } from "../../lib/contextWindow";
import { readBoxaConfig } from "./config";
import {
  describePromptCache,
  isBoxaClaude,
  promptCacheOf,
  scaleUsage,
  type LiveTokenUsage,
  type PromptCache,
} from "./threadContext.logic";

const CACHE_REFRESH_MS = 15_000;

const CACHE_SOURCE: Record<PromptCache["source"], string> = {
  expiry: "Expiry reported by T3",
  ttl: "Cache lifetime reported by T3",
  assumed: "T3 did not report a cache lifetime. Assuming 1 hour.",
};

/** T3's context row, with Boxa's scale and cache countdown for Claude. Otherwise T3's row as is. */
export function BoxaThreadContext({
  usage,
  live,
  providerInstanceId,
}: {
  readonly usage: ContextWindowSnapshot;
  readonly live: LiveTokenUsage | null | undefined;
  readonly providerInstanceId: string | null;
}) {
  const [config] = useState(() => readBoxaConfig());
  const locale = useFormattingLocale();
  if (config === null || !isBoxaClaude(providerInstanceId)) {
    return <ThreadDetailsContext usage={usage} />;
  }
  const cache = promptCacheOf(usage, live);
  const cacheRow = cache ? (
    <PromptCacheRow key={`${cache.source}:${cache.expiresAt}`} cache={cache} locale={locale} />
  ) : null;
  if (config.displayLimit === 0) {
    return <ThreadDetailsContext usage={usage}>{cacheRow}</ThreadDetailsContext>;
  }
  const scaled = scaleUsage(usage, config.displayLimit);
  const note =
    scaled.modelWindow === scaled.usage.maxTokens
      ? null
      : scaled.modelWindow === null
        ? "Boxa scale"
        : `Boxa scale, model window ${formatContextWindowTokens(scaled.modelWindow, locale)}`;
  return (
    <ThreadDetailsContext usage={scaled.usage} tone={scaled.tone} note={note}>
      {cacheRow}
    </ThreadDetailsContext>
  );
}

// Keyed by its deadline, so a new report starts from a fresh clock.
function PromptCacheRow({
  cache,
  locale,
}: {
  readonly cache: PromptCache;
  readonly locale: string | undefined;
}) {
  const [now, setNow] = useState(() => Date.now());
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- Ticks the countdown until unmount.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), CACHE_REFRESH_MS);
    return () => clearInterval(timer);
  }, []);
  const { text, tone } = describePromptCache(cache, now, locale);
  return (
    <UsageRow
      label="Cache (est.)"
      fill={null}
      tone={tone}
      value={text}
      tooltip={
        <>
          <span className="text-foreground">{CACHE_SOURCE[cache.source]}</span>
          <span className="text-muted-foreground">
            {new Date(cache.expiresAt).toLocaleString(locale)}
          </span>
        </>
      }
    />
  );
}
