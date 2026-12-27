# T3 Lab baseline and delegation decision, 2026-12-27

**Decision.** Port the private web client separately. Stop the HOST Auto
to Boxa Full Access prototype at the authorization check, as agreed in
Q38. No live upgrade and no new authority. See [ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md),
[release comparison](../t3-0.1.18-release-notes.md) and
[issue 03](../issues/03-upstream-authorization.md).

## Observed results

Boxa checkout `0689c90`, installed clone `7344d45`, Linux x64. The
installed Lab and checkout had identical `web_hooks.py`. No live state
was used as fixture data. The offline runs used the Boxa image, no network,
an empty temporary HOME and a private loopback shared only by the two
sequential test servers. No provider logins, model turns or prompts.

| Check | 0.1.16 | 0.1.18 |
| --- | --- | --- |
| Real server, CLI, Lab loopback transport and config read | Passed | Passed |
| Same environment and synthetic Project ID | Created | Reopened |
| Empty Codex and Claude threads, one Settled | Created | Both IDs, same Settled thread and both approval-required modes preserved |
| Current private Lab HTML digest | Matches | Mismatch |
| Current ChatView and terminal module names | Both present | Both missing |
| Current `web_hooks.build` on unmodified assets | Four outputs | Rejected at missing ChatView |
| Auto → Auto, mode checks only | Allowed | Allowed |
| Auto → Full Access, new and existing | Denied | Denied |
| Unit assertions, including inheritance and Plan | 19 passed | 19 passed |

The launcher would stop at the HTML digest. The separate offline build
call identifies an additional incompatibility. The first missing file is
`assets/ChatView-CJEK4jYa.js`. The current terminal asset
`assets/collapsible-W_gtMjcM.js` is missing too. 0.1.18 ships
`assets/ChatView-C7QGXF8Z.js`. Updating just filenames or digests cannot
establish send-path compatibility. No private 0.1.18 Lab was installed.

[decisions.mjs](decisions.mjs) checks the tagged source digests and runs
the upstream mode functions with a small synchronous stand-in for Effect
success and failure. Four combinations of Claude and Codex labels cover
both directions and same-provider cases. The mode decision does not
depend on those labels. Each version has 16 creation/send assertions
plus three inheritance and Plan controls. The rejection code is
`runtime_mode_escalation_denied`. See upstream
[mode selection](https://github.com/pingdotgg/t3code/blob/v0.1.18/apps/server/src/mcp/delegatedTaskModes.ts#L38-L74),
[target checks](https://github.com/pingdotgg/t3code/blob/v0.1.18/apps/server/src/mcp/threadAccess.ts#L248-L284)
and the [same-Project rule](https://github.com/pingdotgg/t3code/blob/v0.1.18/apps/server/src/mcp/OrchestratorMcpService.ts#L3539-L3605).
The last rule was read from source. It was not exercised end to end.

[smoke.py](smoke.py) and [blank.cjs](blank.cjs) start real unmodified
servers sequentially, use normal temporary local CLI authorization and
Lab's RPC transport for empty conversations, then check the migrated
state. Only a read-only Project ID lookup uses SQLite. The fixtures
assert the **old** integration's refusal. Preserve this baseline when
adding a positive test for a new port.

The existing Lab MCP tests (six Python cases) and three Node suites
(`test_wake.cjs`, `test_terminal_keys.cjs`, `test_picker.cjs`) also
passed against the checkout. They do not certify new asset compatibility.

**Limits.** No proof of real provider calls, delegated writes, attachment
transfer, live history, login, browser behavior, wake, cancellation,
worktrees or recovery. The [four-way test](../issues/04-prove-host-to-boxa.md)
is blocked. Existing evidence from the owner's actual send failure is in
[issue 01](../issues/01-restrict-thread-cooperation.md).

## Reproduce the baseline

Stage verified releases in a new disposable directory. Use the
[0.1.16](https://github.com/pingdotgg/t3code/releases/tag/v0.1.16) and
[0.1.18](https://github.com/pingdotgg/t3code/releases/tag/v0.1.18)
Linux x64 archives named `t3-<version>-linux-x64.tar.gz`.
The original test used the cached extracted 0.1.16 runtime and verified
the downloaded 0.1.18 archive against its GitHub release digest.

| Object | SHA-256 |
| --- | --- |
| 0.1.16 archive pin | `f1ba7ef3a640126cfdffd328e2ddbc3d634aa251189889f10b2242a481d413ca` |
| 0.1.16 t3 | `2b1bf68473172390ea36885fb73cb5ef1c93e1d5f8d6afcfc380ae607a1f3957` |
| 0.1.16 client/index.html | `3a391f2ed19a3661b8813a950f12fe1d08369dd0c2876099ef37c080f7a25f75` |
| 0.1.18 archive | `f0e117ca1fd9319a6161db432f99db7f51ef26d59e1efdb5dd3001eab97f75b2` |
| 0.1.18 t3 | `50835c62e81c30aa7b340d45792f1a5c91dfb29b188db2f5bb3f67505f884193` |
| 0.1.18 client/index.html | `c047243ae467487f317f0ece29a68db653b15a971bddfbff4054fcdeacb694e1` |

Prepare these read-only mounts in a fresh disposable container.

- `/old` holds the extracted 0.1.16 runtime. Both runtimes have `t3`
  and `client/` directly at their roots.
- `/integration` holds `scripts/t3-host-lab` at `0689c90`.
- `/test` holds the three scripts in this directory and the extracted
  0.1.18 runtime under `new/`. For each version V in 0.1.16 and 0.1.18,
  copy the upstream files from tag `vV`, directory `apps/server/src/mcp/`.
  Save `delegatedTaskModes.ts` as `modes-V.ts` and `threadAccess.ts` as
  `access-V.ts`. See the exact expected digests in the mode fixture.

Use an unprivileged user in the Boxa image with Node 22.24 or compatible
and Python 3, no network, no host sockets, no capabilities, no new
privileges, read-only root and a fresh executable 580 MiB tmpfs at
`/tmp`. The run used two CPUs, 1600 MiB memory and 200 PIDs. Do not mount
the user's profiles, live database, Docker socket or working repositories.
Run these commands **inside that disposable container only**.

```sh
set -eu
cd /tmp
export HOME=/tmp/user CI=1
export XDG_CONFIG_HOME=$HOME/.config XDG_STATE_HOME=$HOME/.local/state XDG_CACHE_HOME=$HOME/.cache
mkdir -p "$HOME"
node --experimental-strip-types /test/decisions.mjs
python3 -IBu /test/smoke.py
```

Discard the container including its tmpfs. Do not commit distribution
archives, upstream sources, runtime logs, session data or databases.
