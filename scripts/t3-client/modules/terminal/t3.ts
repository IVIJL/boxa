// The only file of this module that imports T3 code. A renamed T3 export is fixed here.
import { runAtomCommand } from "@t3tools/client-runtime/state/runtime";
import type { EnvironmentId } from "@t3tools/contracts/baseSchemas";
import type { ScopedThreadRef } from "@t3tools/contracts/environment";
import { ProviderInstanceId } from "@t3tools/contracts/providerInstance";
import type { TerminalSessionSnapshot } from "@t3tools/contracts/terminal";
import type { TerminalBufferState } from "@t3tools/client-runtime/state/terminal";

import { appAtomRegistry } from "../../rpc/atomRegistry";
import { serverEnvironment } from "../../state/server";
import { terminalEnvironment } from "../../state/terminal";

export type { EnvironmentId, ScopedThreadRef, TerminalBufferState, TerminalSessionSnapshot };

/** The action behind T3's own "check again" for one provider. The result arrives with its state. */
export const checkProvider = (environment: string, instance: string): Promise<unknown> =>
  runAtomCommand(
    appAtomRegistry,
    serverEnvironment.refreshProviders,
    {
      environmentId: environment as EnvironmentId,
      input: { instanceId: ProviderInstanceId.make(instance), fresh: true, refreshModels: true },
    },
    { reportFailure: false, reportDefect: false },
  );

/** Follows one shell until the returned function is called. Null when T3 cannot tell. */
export function observeShell(
  ref: ScopedThreadRef,
  terminalId: string,
  listener: (shell: TerminalBufferState | null) => void,
): () => void {
  const { environmentId, threadId } = ref;
  return appAtomRegistry.subscribe(
    terminalEnvironment.observe({ environmentId, input: { threadId, terminalId } }),
    (result) => {
      if (result._tag === "Failure") listener(null);
      else if (result._tag === "Success" && result.value.version > 0) listener(result.value);
    },
    { immediate: true },
  );
}
