// oxlint-disable t3code/no-rpc-permission-bypass -- Wraps the fake server's own handler.
// Renders the whole T3 app against its in-process environment and serves chosen token usage.
// Imports only T3 code, so the same fixture runs on a stock checkout.
import { createMemoryHistory } from "@tanstack/react-router";
import {
  NodeId,
  ProviderThreadId,
  ProviderTurnId,
  type ThreadId,
} from "@t3tools/contracts/baseSchemas";
import {
  ORCHESTRATION_V2_WS_METHODS,
  type OrchestrationV2ProviderTurnTokenUsage,
  type OrchestrationV2ThreadProjection,
  type OrchestrationV2ThreadStreamItem,
} from "@t3tools/contracts/orchestrationV2";
import { ProviderDriverKind, ProviderInstanceId } from "@t3tools/contracts/providerInstance";
import { DEFAULT_CLIENT_SETTINGS } from "@t3tools/contracts/settings";
import * as DateTime from "effect/DateTime";
import * as Effect from "effect/Effect";
import * as Queue from "effect/Queue";
import * as Stream from "effect/Stream";
import { expect, vi } from "vite-plus/test";
import { page } from "vite-plus/test/browser";

import { AppRoot } from "~/AppRoot";
import "~/components/ChatView";
import "~/index.css";
import { __setClientSettingsForTests } from "~/hooks/useSettings";
import { getRouter } from "~/router";
import {
  answerRpc,
  CLAUDE_PROVIDER,
  CODEX_PROVIDER,
  ENVIRONMENT_ID,
  fakeDriver,
  installFakeEnvironment,
  threadWithHistory,
} from "../../../../test/fakeEnvironment";
import { render } from "../../../../test/render";

export const CLAUDE_BOXA = "claudeAgent-p0123456789abcdef0123";
export const CLAUDE_HOST = "claudeAgent-host";
export const CODEX_BOXA = "codex-p0123456789abcdef0123";
export const CLAUDE_OTHER = "claude-personal";

const PROVIDERS = [
  { ...CLAUDE_PROVIDER, instanceId: CLAUDE_BOXA },
  { ...CLAUDE_PROVIDER, instanceId: CLAUDE_HOST },
  { ...CLAUDE_PROVIDER, instanceId: CLAUDE_OTHER },
  { ...CODEX_PROVIDER, instanceId: CODEX_BOXA },
];

export interface ThreadUsage {
  readonly name: string;
  readonly instanceId: string;
  readonly usage: OrchestrationV2ProviderTurnTokenUsage | null;
  /** A compaction that finished later than the usage report. */
  readonly compactedAt?: string;
}

type Projection = OrchestrationV2ThreadProjection;

function withUsage(projection: Projection, input: ThreadUsage): Projection {
  const at = DateTime.makeUnsafe("2026-03-17T19:12:28.000Z");
  const driver = ProviderDriverKind.make(
    input.instanceId.startsWith("codex") ? "codex" : "claudeAgent",
  );
  const providerThreadId = ProviderThreadId.make(`provider-${input.name}`);
  const last = projection.visibleTurnItems.at(-1)!;
  const compaction = input.compactedAt
    ? [
        {
          ...last,
          position: last.position + 1,
          sourceItemId: "compaction" as never,
          item: {
            ...last.item,
            id: "compaction" as never,
            ordinal: last.item.ordinal + 1,
            providerThreadId,
            type: "compaction",
            driver: null,
            beforeTokenCount: input.usage?.usedTokens ?? 0,
            afterTokenCount: 20_000,
            completedAt: DateTime.makeUnsafe(input.compactedAt),
            updatedAt: DateTime.makeUnsafe(input.compactedAt),
          } as never,
        },
      ]
    : [];
  return {
    ...projection,
    thread: { ...projection.thread, activeProviderThreadId: providerThreadId },
    visibleTurnItems: [...projection.visibleTurnItems, ...compaction],
    providerThreads: [
      {
        id: providerThreadId,
        driver,
        providerInstanceId: ProviderInstanceId.make(input.instanceId),
        providerSessionId: null,
        appThreadId: projection.thread.id,
        ownerNodeId: null,
        nativeThreadRef: null,
        nativeConversationHeadRef: null,
        status: "idle",
        firstRunOrdinal: 1,
        lastRunOrdinal: 1,
        handoffIds: [],
        forkedFrom: null,
        pendingBackgroundTasks: [],
        contextUsage: null,
        nativeMetadata: null,
        goal: null,
        createdAt: at,
        updatedAt: at,
      },
    ],
    providerTurns:
      input.usage === null
        ? []
        : [
            {
              id: ProviderTurnId.make(`turn-${input.name}`),
              providerThreadId,
              nodeId: NodeId.make(`node-${input.name}`),
              runAttemptId: null,
              nativeTurnRef: null,
              ordinal: 1,
              status: "completed",
              startedAt: at,
              completedAt: at,
              tokenUsage: input.usage,
            },
          ],
  };
}

const subscribeThread = ORCHESTRATION_V2_WS_METHODS.subscribeThread;
type Subscribe = (input: {
  readonly threadId: ThreadId;
}) => Stream.Stream<OrchestrationV2ThreadStreamItem>;

/** Opens the app on the first thread. `at` fixes the clock; the app's own timeouts stay real. */
export async function openApp(threads: ReadonlyArray<ThreadUsage>, at: string) {
  await using stack = new AsyncDisposableStack();
  vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"], now: Date.parse(at) });
  stack.defer(() => void vi.useRealTimers());
  await page.viewport(1600, 1000);
  const fixtures = threads.map((thread) =>
    threadWithHistory(thread.name, 1, {
      instanceId: ProviderInstanceId.make(thread.instanceId),
      model: thread.instanceId.startsWith("codex") ? "gpt-5.4" : "claude-opus-4-6",
    }),
  );
  stack.use(
    installFakeEnvironment(fixtures, {
      providers: PROVIDERS,
      // Lab registers one instance per Project; T3 offers only the ones its settings enable.
      settings: {
        providerInstances: Object.fromEntries(
          PROVIDERS.map(({ instanceId, driver }) => [instanceId, { driver, enabled: true }]),
        ),
      },
    }),
  );
  const lease = await Effect.runPromise(
    Effect.scoped(fakeDriver.connect({ target: { environmentId: ENVIRONMENT_ID } } as never)),
  );
  const client = lease.session.client as unknown as Record<string, Subscribe>;
  // The fake client looks its handler up per call, so ours steps aside while it asks for T3's.
  let ours: Disposable;
  stack.defer(() => ours[Symbol.dispose]());
  const original: Subscribe = (input) => {
    ours[Symbol.dispose]();
    try {
      return client[subscribeThread]!(input);
    } finally {
      ours = answerRpc(subscribeThread, subscribe as never);
    }
  };
  const current = new Map(threads.map((thread) => [thread.name, thread]));
  const live = new Map<
    string,
    { queue: Queue.Queue<OrchestrationV2ThreadStreamItem>; base: Projection }
  >();
  let sequence = 1000;
  const subscribe: Subscribe = (input) =>
    Stream.unwrap(
      Effect.gen(function* () {
        const queue = yield* Queue.unbounded<OrchestrationV2ThreadStreamItem>();
        const first = original(input).pipe(
          Stream.map((item): OrchestrationV2ThreadStreamItem => {
            const thread = current.get(input.threadId);
            if (item.kind !== "snapshot" || !thread) return item;
            live.set(input.threadId, { queue, base: item.projection });
            return { ...item, projection: withUsage(item.projection, thread) };
          }),
        );
        return Stream.merge(first, Stream.fromQueue(queue));
      }),
    );
  ours = answerRpc(subscribeThread, subscribe as never);
  __setClientSettingsForTests({
    ...DEFAULT_CLIENT_SETTINGS,
    onboardingCompletedAt: "2026-01-01T00:00:00.000Z",
    threadDetailsItems: { context: true },
  });
  const pathOf = (name: string) => `/${ENVIRONMENT_ID}/${name}`;
  const router = getRouter(createMemoryHistory({ initialEntries: [pathOf(threads[0]!.name)] }));
  await router.load();
  // AppRoot brings its own router.
  stack.use(await render(<AppRoot router={router} />, { router: false }));
  await showDetails(threads[0]!.name);
  const owned = stack.move();
  return {
    open: async (name: string) => {
      await router.navigate({ to: pathOf(name) as never });
      await showDetails(name);
    },
    /** The server reports new usage for a thread that is on screen. */
    report: (thread: ThreadUsage) => {
      const target = live.get(thread.name);
      if (!target) throw new Error(`${thread.name} is not on screen`);
      current.set(thread.name, thread);
      sequence += 1;
      Effect.runSync(
        Queue.offer(target.queue, {
          kind: "snapshot",
          snapshotSequence: sequence,
          projection: withUsage(target.base, thread),
        } as never),
      );
    },
    [Symbol.asyncDispose]: () => owned.disposeAsync(),
  };
}

const card = () => document.querySelector("[data-thread-details-card]");

/** The first load of the app takes longer than vi.waitFor's default second. */
export function settle(check: () => void): Promise<void> {
  return vi.waitFor(check, 8_000);
}

async function showDetails(name: string) {
  await expect.element(page.getByText(`Answer 0 for ${name}.`), { timeout: 8_000 }).toBeVisible();
  if (!card()) await page.getByRole("button", { name: "Toggle thread details panel" }).click();
  await settle(() => expect(card()).not.toBeNull());
}

export function contextRow(): HTMLElement | null {
  return card()?.querySelector<HTMLElement>('[aria-label^="Context:"]') ?? null;
}

export function cacheRows(): string[] {
  return [...(card()?.querySelectorAll<HTMLElement>('[aria-label^="Cache"]') ?? [])].map(
    (row) => row.getAttribute("aria-label") ?? "",
  );
}

/** What the user reads from the row: value, spoken share, bar and value color, compaction tick. */
export function readContextRow() {
  const row = contextRow();
  if (!row) return null;
  const [, bar, value] = row.children as unknown as HTMLElement[];
  const barParts = [...(bar?.children ?? [])] as HTMLElement[];
  const fill = barParts.find((part) => !part.hasAttribute("aria-hidden"));
  const tick = barParts.find((part) => part.hasAttribute("aria-hidden"));
  return {
    // Newer T3 appends the tooltip details to the name.
    label: row.getAttribute("aria-label")?.split(". ")[0],
    value: value?.textContent,
    width: fill?.style.width,
    tick: tick?.style.left ?? null,
    bar: fill?.className.match(/\bbg-(?:error|warning|success|muted-foreground)\b/)?.[0],
    text: value?.className.match(/\btext-(?:error|warning|success)-foreground\b/)?.[0] ?? "plain",
    painted: fill ? getComputedStyle(fill).backgroundColor : null,
  };
}
