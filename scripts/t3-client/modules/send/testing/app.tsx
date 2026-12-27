// Renders the whole T3 app against its in-process environment and records what it sends.
// Imports only T3 code, so the same fixture runs on a stock checkout.
import { createMemoryHistory } from "@tanstack/react-router";
import { scopeProjectRef } from "@t3tools/client-runtime/environment";
import {
  NodeId,
  ProviderSessionId,
  RuntimeRequestId,
  ThreadId,
} from "@t3tools/contracts/baseSchemas";
import { ORCHESTRATION_V2_WS_METHODS } from "@t3tools/contracts/orchestrationV2";
import { ProviderInstanceId } from "@t3tools/contracts/providerInstance";
import { WS_METHODS } from "@t3tools/contracts/rpc";
import { DEFAULT_CLIENT_SETTINGS } from "@t3tools/contracts/settings";
import * as DateTime from "effect/DateTime";
import * as Effect from "effect/Effect";
import { expect, vi } from "vite-plus/test";
import { cdp, page, userEvent } from "vite-plus/test/browser";

import { AppRoot } from "~/AppRoot";
import "~/components/ChatView";
import "~/index.css";
import { DraftId, useComposerDraftStore } from "~/composerDraftStore";
import { __setClientSettingsForTests } from "~/hooks/useSettings";
import { getRouter } from "~/router";
import {
  answerRpc,
  CLAUDE_PROVIDER,
  CODEX_PROVIDER,
  dispatchedCommands,
  ENVIRONMENT_ID,
  installFakeEnvironment,
  PROJECT_ID,
  threadWithHistory,
} from "../../../../test/fakeEnvironment";
import { render } from "../../../../test/render";

export { ENVIRONMENT_ID, PROJECT_ID };
export const CLAUDE_BOXA = "claudeAgent-p0123456789abcdef0123";
export const CLAUDE_HOST = "claudeAgent-host";
export const CODEX_BOXA = "codex-p0123456789abcdef0123";
export const CODEX_HOST = "codex-host";

const CLAUDE_MODELS = [
  ...CLAUDE_PROVIDER.models,
  { slug: "claude-sonnet-4-6", name: "Claude Sonnet 4.6", isCustom: false, capabilities: null },
];
const provider = (instanceId: string, displayName: string) =>
  instanceId.startsWith("codex")
    ? { ...CODEX_PROVIDER, instanceId, displayName }
    : { ...CLAUDE_PROVIDER, models: CLAUDE_MODELS, instanceId, displayName };
const PROVIDERS = [
  provider(CLAUDE_BOXA, "Claude Boxa"),
  provider(CLAUDE_HOST, "Claude HOST"),
  provider(CODEX_BOXA, "Codex Boxa"),
  provider(CODEX_HOST, "Codex HOST"),
];
export const modelOf = (instanceId: string) =>
  instanceId.startsWith("codex") ? "gpt-5.4" : "claude-opus-4-6";

const PNG = Uint8Array.from(
  atob(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
  ),
  (char) => char.charCodeAt(0),
);

/** Accepts attachment uploads without sending their bytes, until disposed. */
function acceptUploads(ready: () => Promise<void>): Disposable {
  let count = 0;
  const stack = new DisposableStack();
  stack.use(
    answerRpc(WS_METHODS.attachmentsCreateUploadUrl, () => {
      count += 1;
      return Effect.succeed({
        attachmentId: `upload-${count}`,
        relativeUrl: "/upload",
        expiresAt: 0,
      });
    }),
  );
  stack.use(
    answerRpc(WS_METHODS.assetsCreateUrl, () =>
      Effect.succeed({ relativeUrl: "/uploaded", expiresAt: 0 }),
    ),
  );
  const status = vi.spyOn(XMLHttpRequest.prototype, "status", "get").mockReturnValue(200);
  const send = vi.spyOn(XMLHttpRequest.prototype, "send").mockImplementation(function (
    this: XMLHttpRequest,
  ) {
    void ready().then(() => this.dispatchEvent(new ProgressEvent("load")));
  });
  stack.defer(() => {
    send.mockRestore();
    status.mockRestore();
  });
  return stack;
}

/** Drops the random id T3 gives an image placed in the text. */
const stable = (text: string) => text.replace(/image_[0-9a-f-]+/g, "image");

/** One turn as it leaves for the T3 server, without its random ids and times. */
export interface SentTurn {
  readonly kind: "new thread" | "turn";
  readonly threadId: string;
  readonly projectId?: string;
  readonly instanceId: string | undefined;
  readonly model: string | undefined;
  readonly text: string;
  readonly attachments: number;
  /** The mode the turn runs in: the launch's own, or the thread's after the last change. */
  readonly runtimeMode: string;
}

interface OutboundTurn {
  readonly threadId: string;
  readonly runtimeMode?: string;
  readonly projectId?: string;
  readonly modelSelection?: { readonly instanceId: string; readonly model: string };
  readonly text?: string;
  readonly attachments?: ReadonlyArray<unknown>;
  readonly initialMessage?: {
    readonly text: string;
    readonly attachments: ReadonlyArray<unknown>;
  };
}

export interface AppThread {
  readonly name: string;
  readonly instanceId: string;
  /** The agent waits for the user to approve a command. With "feedback" a refusal can have a reason. */
  readonly approval?: true | "feedback";
}

const pendingApproval = (name: string, supportsFeedback: boolean) => ({
  id: RuntimeRequestId.make(`approval-${name}`),
  nodeId: NodeId.make(`approval-${name}`),
  providerTurnId: null,
  nativeRequestRef: null,
  kind: "command" as const,
  status: "pending" as const,
  responseCapability: {
    type: "live" as const,
    providerSessionId: ProviderSessionId.make(`session-${name}`),
    supportsFeedback,
  },
  createdAt: DateTime.makeUnsafe("2026-03-17T19:12:28.000Z"),
  resolvedAt: null,
});

export async function openSendApp(input: {
  readonly threads: ReadonlyArray<AppThread>;
  /** Opens an unsent thread of this name first, on this instance. */
  readonly draft?: AppThread;
  /** Changes the providers the server reports. */
  readonly providers?: (provider: (typeof PROVIDERS)[number]) => Record<string, unknown>;
  readonly holdTurns?: boolean;
}) {
  await using stack = new AsyncDisposableStack();
  await page.viewport(1500, 950);
  sessionStorage.clear();
  const fixtures = input.threads.map(({ name, instanceId, approval }) => ({
    ...threadWithHistory(name, 1, {
      instanceId: ProviderInstanceId.make(instanceId),
      model: modelOf(instanceId),
    }),
    ...(approval ? { runtimeRequests: [pendingApproval(name, approval === "feedback")] } : {}),
  }));
  stack.use(
    installFakeEnvironment(fixtures, {
      acceptCommands: true,
      holdCommand: (command) => input.holdTurns === true && command.type === "message.dispatch",
      providers: PROVIDERS.map((entry) => input.providers?.(entry) ?? entry),
      settings: {
        providerInstances: Object.fromEntries(
          PROVIDERS.map(({ instanceId, driver }) => [instanceId, { driver, enabled: true }]),
        ),
      },
    }),
  );
  let uploadsReady = Promise.resolve();
  stack.use(acceptUploads(() => uploadsReady));
  const launches: OutboundTurn[] = [];
  stack.use(
    answerRpc(ORCHESTRATION_V2_WS_METHODS.launchThread, (launch: OutboundTurn) => {
      launches.push(launch);
      return Effect.never;
    }),
  );
  __setClientSettingsForTests({
    ...DEFAULT_CLIENT_SETTINGS,
    onboardingCompletedAt: "2026-01-01T00:00:00.000Z",
    threadDetailsItems: { context: true },
  });
  const drafts = useComposerDraftStore.getState();
  const draftId = DraftId.make(`draft-${input.draft?.name}`);
  if (input.draft) {
    drafts.setProjectDraftThreadId(scopeProjectRef(ENVIRONMENT_ID, PROJECT_ID), draftId, {
      threadId: ThreadId.make(input.draft.name),
    });
    drafts.setModelSelection(
      draftId,
      {
        instanceId: ProviderInstanceId.make(input.draft.instanceId),
        model: modelOf(input.draft.instanceId),
      },
      { explicit: true },
    );
  }
  const pathOf = (name: string) =>
    name === input.draft?.name ? `/draft/${draftId}` : `/${ENVIRONMENT_ID}/${name}`;
  const first = input.draft?.name ?? input.threads[0]!.name;
  const router = getRouter(createMemoryHistory({ initialEntries: [pathOf(first)] }));
  await router.load();
  // AppRoot brings its own router.
  stack.use(await render(<AppRoot router={router} />, { router: false }));
  const editor = page.getByTestId("composer-editor");
  const shown = async (name: string) => {
    if (name !== input.draft?.name) {
      await expect
        .element(page.getByText(`Answer 0 for ${name}.`), { timeout: 8_000 })
        .toBeVisible();
    }
    await expect.element(editor, { timeout: 8_000 }).toBeVisible();
    await vi.waitFor(() => expect(permissionsTrigger()).toBeDefined(), 8_000);
  };
  await shown(first);
  const owned = stack.move();

  const sent = (): ReadonlyArray<SentTurn> => {
    const modes = new Map<string, string>();
    const turns: SentTurn[] = launches.map((launch) => ({
      kind: "new thread",
      threadId: launch.threadId,
      ...(launch.projectId === undefined ? {} : { projectId: launch.projectId }),
      instanceId: launch.modelSelection?.instanceId,
      model: launch.modelSelection?.model,
      text: stable(launch.initialMessage?.text ?? ""),
      attachments: launch.initialMessage?.attachments.length ?? 0,
      runtimeMode: launch.runtimeMode ?? "none",
    }));
    for (const command of dispatchedCommands()) {
      if (command.type === "thread.runtime-mode.set") {
        modes.set(command.threadId, command.runtimeMode);
      } else if (command.type === "message.dispatch") {
        turns.push({
          kind: "turn",
          threadId: command.threadId,
          instanceId: command.modelSelection?.instanceId,
          model: command.modelSelection?.model,
          text: stable(command.text),
          attachments: command.attachments.length,
          // The fake server stores every thread in Full Access.
          runtimeMode: modes.get(command.threadId) ?? "full-access",
        });
      }
    }
    return turns;
  };

  return {
    editor,
    sent,
    launches,
    open: async (name: string) => {
      await router.navigate({ to: pathOf(name) as never });
      await shown(name);
    },
    type: async (text: string) => {
      await userEvent.click(editor);
      await cdp().send("Input.insertText", { text });
    },
    attachImage: async (name: string) => {
      const clipboardData = new DataTransfer();
      clipboardData.items.add(new File([PNG, name], name, { type: "image/png" }));
      editor
        .element()
        .dispatchEvent(
          new ClipboardEvent("paste", { clipboardData, bubbles: true, cancelable: true }),
        );
      await expect.element(page.getByRole("img", { name })).toBeVisible();
    },
    /** Uploads from now on finish when the returned function is called. */
    holdUploads: () => {
      const { promise, resolve } = Promise.withResolvers<void>();
      uploadsReady = promise;
      return resolve;
    },
    /** Picks a model the way a draft remembers it, without opening the picker. */
    pickModel: (selection: { readonly instanceId: string; readonly model: string }) =>
      drafts.setModelSelection(
        draftId,
        { ...selection, instanceId: ProviderInstanceId.make(selection.instanceId) },
        { explicit: true },
      ),
    pressEnter: async () => {
      await userEvent.click(editor);
      await userEvent.keyboard("{Enter}");
    },
    clickSend: () => page.getByRole("button", { name: "Submit message", exact: true }).click(),
    [Symbol.asyncDispose]: () => owned.disposeAsync(),
  };
}

/** T3 shows its permission chip only for a mode other than the default, else in the model picker. */
function permissionsTrigger(): HTMLElement | undefined {
  const triggers = document.querySelectorAll<HTMLElement>(
    'button[aria-label^="Permissions: "], button[data-composer-shortcut~="composer.mode"]',
  );
  return [...triggers].find((trigger) => trigger.checkVisibility({ visibilityProperty: true }));
}

async function withPermissions<Result>(use: (items: HTMLElement[]) => Result): Promise<Result> {
  const readItems = () => [
    ...document.querySelectorAll<HTMLElement>('[data-composer-permissions] [role="menuitemradio"]'),
  ];
  const inPicker = () => document.querySelector<HTMLElement>("[data-composer-permissions-trigger]");
  await userEvent.click(permissionsTrigger()!);
  await vi.waitFor(() => expect(inPicker() ?? readItems()[0]).toBeDefined());
  const footer = inPicker();
  if (footer) await userEvent.click(footer);
  await vi.waitFor(() => expect(readItems()).not.toHaveLength(0));
  const result = use(readItems());
  // A pick closes the menu by itself, and in the model picker only the menu.
  await vi.waitFor(async () => {
    if (readItems().length === 0 && !inPicker()) return;
    await userEvent.keyboard("{Escape}");
    expect(readItems().length === 0 && !inPicker()).toBe(true);
  }, 5_000);
  return result;
}

/** The permission modes on offer and the one on screen, as the user reads them. */
export function readPermissions() {
  return withPermissions((items) => ({
    offered: items.map((item) => item.getAttribute("aria-label")),
    shown: items
      .find((item) => item.getAttribute("aria-checked") === "true")
      ?.getAttribute("aria-label"),
  }));
}

export async function pickPermission(label: string): Promise<void> {
  await withPermissions((items) =>
    items.find((item) => item.getAttribute("aria-label") === label)!.click(),
  );
}

/** Waits a few frames and tasks, for asserting that nothing more happens. */
export async function quiet(): Promise<void> {
  for (let turn = 0; turn < 5; turn++) {
    await new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 10)));
  }
}
