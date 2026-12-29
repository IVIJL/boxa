# Boxa T3 Lab

Run `boxa t3 install --lab` once, then `boxa t3 --lab` or the **Boxa T3 Lab**
shortcut for each browser profile. In a checkout use `./docker-run.sh` in
place of `boxa`. The shortcut signs the
browser into the local picker and forwards to T3 at http://127.0.0.1:39830/.
Use the sidebar button **Projekty** or **Alt+Shift+P**. For a separate entry
to the same chooser in an already paired profile, visit http://127.0.0.1:39831/.

1. Find a known Boxa project or a direct child of `~/Projekty`. The **V T3**
   filter shows projects already registered with this lab. Search by name
   or path. The recent list belongs to the browser profile.
2. Select **Přidat**, **Spustit** or **Otevřít**. The selection starts the
   chosen Boxa if necessary, checks the identity of the container and opens
   an existing unsettled, unsnoozed thread or creates an empty one.
   New empty threads use T3's exact `New thread` placeholder so the first
   message triggers native title generation. For Codex text generation the
   launcher relays the private schema and last-message files across Docker
   while keeping the prompt on stdin. The host temp directory is never mounted.
   For existing conversations
   named `Nové vlákno`, use **Regenerate title** or **Rename thread**.
   No prompt is sent on registration. The first registration may take a moment.
   After a reboot you can send to an existing Boxa thread directly.
3. Switch active projects and threads directly in T3. For a new project
   always use **Projekty**. T3's generic add-folder action bypasses Boxa
   registration. The lab has its own T3 database.

## No project

Select **No project** and a **HOST WSL** instance of Claude or Codex with
`offerHost` enabled. Specify the target directories in your message. The
agent runs as your host user, outside a Container, subject to the selected
CLI's permissions. The Lab starts it in the thread's own scratch directory.
No Project enrollment, Boxa terminal or automatic Container start is involved.

On startup the Lab scopes the HOST choices to T3's existing scratch project,
keeping explicit per-provider opt-outs. For a newly created **No project**
workspace, reopen the Lab when idle if these choices are missing. Leave
global providers disabled. The web Auto default for registered Projects
does not extend to scratch chats.

## Wake on send

Opening history and background probes leave Containers stopped. When
you send to a registered Boxa provider in the usual single-model composer,
the Lab checks the Project, provider and Container. On a cold start it
wakes the Container, requests attachment synchronization and refreshes
the selected provider. If **Otevřít** restarts a known Project, each Boxa
provider gets a fresh check on its next send even when Docker reuses the ID.
For running Containers the active web client can preload model availability
from T3 for up to 60 seconds. During use the client requests a catalog check
roughly every 40 seconds. Each background check that reaches T3 opens a
short-lived read session and requests revocation when it finishes.
Every send still checks the Project route, mount and Container identity.
The composer continues after the selected agent is ready. It retains the
draft on failure or a change of destination.
HOST WSL skips this check. First register new Projects via the picker.

The chat shows a sleeping state based on Docker inventory. The progress
notice appears only for a provider last reported asleep in the selected
Project. The server verifies every eligible send even when the notice is hidden.
Providers stay enabled to preserve the selected instance and its models. The stock server
can still record probe errors for sleeping providers in logs and settings.
Single-model web sends are covered. Use **Boxa → Spustit Boxu** for
automations, multi-model sends, the CLI and other entry points.
In a local thread, **Ctrl+J** toggles the embedded terminal and
**Ctrl+Alt+J** opens a WezTerm tab on Windows. When either shortcut
creates a shell in a stopped Boxa, confirm the Project and its saved
Compose preference before startup. The same check applies to **Run in terminal**
on local chat code blocks. The arrow waits for zsh's line editor before
writing. A terminal start refreshes just the Project's Boxa providers
through T3's native refresh action without delaying the shell.
The WebSocket protocol and model requests are unchanged.

## Boxa and Docker Compose

Open **Projekty / Boxy** (Alt+Shift+P) and expand **Boxa** beside a folder.
The folder button still opens T3. The controls start, restart or stop the
Boxa while leaving the open thread in place. The panel refreshes every five
seconds while visible. It includes Boxas launched from the CLI.

Choose **Git worktrees → Zobrazit** on a running Boxa for a snapshot.
**Obnovit** checks again. Each row shows branch, location, change state,
ignored files and locks. Size is disk usage for linked trees inside the
Project. The main checkout shares objects with them so its size is omitted.
Checks run as node in the verified Container and never wake a stopped Boxa.
Only the first 32 entries are shown. External or unverifiable paths and
timed-out checks have no inferred clean state. A clean status alone cannot
show that a checkout is idle or safe to remove. The panel cannot remove it.

**Zastavit všechny** shows all running project Boxas in the local catalog,
even when the list is filtered. Check the preview for work in progress.
Lab can flag incomplete T3 runs but cannot see unsaved work in other apps.
The server checks the confirmed IDs, start times, project identities and
activity again and stops each selected Boxa with the usual steps of the CLI, three
at the same time at most. It goes on after an error, also in a quit, skips a Project whose activity
changed after the confirmation and names both. It skips containers
outside the catalog and never passes the volume cleanup flag. The usual
Boxa inner Docker shutdown applies, including removal of anonymous volumes.

`stopping.py` runs the CLI for one confirmed Container and reads the report of
`boxa stop` (seventh amendment of ADR 0035). Its other output is dropped. The last
operation is kept in memory. `/progress` answers with it from the same port and
with the same login, without a Docker call and without the lock of the running
action. A browser that lost the connection only reads there and never sends the stop
again. The Python here is loaded once, so restart the Lab after an update, and reload
pages that were open before.

A stop, a stop of all and a quit that get stuck before their outer stop go on in a
recovery window (eleventh amendment of ADR 0035). `stopping.py` has the clock, the
countdown and the only decision. Every step on the Container is one run of the CLI, which
checks the target again. A waiting Project gives its place away, so three of them do not
hold up a healthy one. `/recovery` takes a choice next to the running action. Its body has
only the random numbers of the operation and of the window that the server gave, never a
target. Nothing for an agent leads there: neither `lab_mcp.py` nor a provider tool has it.
A cancel and a stop are decided under one lock, so a run that was not started before the
cancel does not start. Nothing is kept for the next start of the Lab but
`browser-cleanup.json`, the accesses that Agent-browser left open and that nobody has
acknowledged.

Compose controls appear when a standard Compose file is found in the
project root or under `docker/`. **Up** runs `docker compose up -d` against
the inner Docker daemon as node, adding `-f docker/<file>` for nested files.
**Stop** stops the stack while keeping the Boxa running. Status reflects
container states, not service health. The checkbox saves the file choice
by canonical project path under the Lab state directory in `compose-auto.json`.
It is off by default. Enabling it does not start anything immediately.
When the web picker starts or restarts the Boxa, the stack starts in the
background. Opening an already running Boxa, viewing a thread or starting
one via the shell does not trigger it. If the selected file disappears or
changes location, select the new configuration by toggling the setting.

## Automatic history

Selecting a real project in **Projekty** checks for changes in the shared
Codex and Claude profiles. The picker calls T3's native session scanner
and importer for the selected project ID and expected workspace root.
The first selection may take longer. A metadata fingerprint skips unchanged
scans for up to 30 minutes. Reopening from the picker checks again. Switching
threads in T3 does not initiate a scan.

T3 v0.1.18 scans recent session files (30 days) with a limit of 200 messages
per transcript and additional size and scan limits. Native session IDs let
the corresponding Boxa provider resume the conversation. Existing active,
settled and snoozed threads retain their state. Newly imported conversations
use Supervised mode and stay under **Settled**. Expand that section to resume
a conversation. Later imports leave threads you reopened active. The original T3 web
on port 39730 retains its database, including T3-only metadata, attachments
and separate nested projects. Updates occur on selection. There is no continuous
two-way synchronization. Avoid simultaneous turns in the same native session
from different clients.

The scanner reads machine-wide enabled providers and deduplicates their
homes. During the serialized scan, the picker explicitly disables the
selected pair in other registered projects and temporarily enables just
that pair for discovery. The other projects retain their effective choices.
The helper restores global flags through T3's settings API in a finally
block. A private pending-import journal allows recovery at startup and on
the next picker selection. Wake waits for recovery. Invalid journals are
set aside as `quarantined-import-*.json` after restoring the known managed
provider flags. An ambiguous setup skips the scan. Use the
picker again to retry. No model request is part of import.

## Execution

The two **Boxa <project>** providers run Codex and Claude in the matching
Container. The optional **HOST WSL** choices (off in new installations)
run the unmodified host CLIs with the WSL user's access. Choose the provider
instance and model in a new thread when switching trust level. When the
picker needs to create an empty thread, it starts with Boxa Codex. Lab leaves
the project's chat model unset so T3 can carry the active model into new
threads. Reopening the Project keeps your choice or reset.

New Labs start with **Agent browser access** off. Enable it for all Projects
or a specific Project in [Settings → Browser → Agent access](../../docs/t3.md#agent-access).
Reinstalling or restarting preserves the choice. Boxa's isolated
`agent-browser` is independent of this setting.

The single-model web composer uses
Full access for a verified Boxa provider. HOST starts Supervised unless
the owner opts into Auto for single-agent web sends in local Lab Projects.
Use `desktop.json` next to `preferences.json` to select `hostComposerMode`
(`approval-required` or `auto`). Set `windowsBrowser` or `linuxBrowser` with
`boxa t3 install --lab --browser chrome-app` or `--browser system`.
See [Desktop launchers](../../docs/t3.md#desktop-launchers) for pinning and Linux desktop icons.
Changing the provider or reloading the page rechecks the default. Under
the Auto default, a manual Supervised selection persists for that thread
and provider across page navigation in the same tab, storage permitting.
The web composer blocks Full access and Auto-accept edits on HOST.
Multi-model sends, server defaults and stored imports remain Supervised. See
[Lab preferences](../../docs/t3.md#lab-preferences) for host settings and
the built-in Thread details panel. The integrated terminal follows the project into
Docker even when the agent is native. New interactive tabs use the same
`zsh` profile as a regular Boxa attach. Explicit commands and non-TTY input
to the terminal wrapper still use Bash. Git and T3 server features use WSL.

**Use trusted projects only. An agent in a Boxa can run code on the host
through Git**. Examples include filters, textconv, SSH commands, credential
helpers, merge drivers and signing programs (`gpg.program`). Repository
configuration such as `core.worktree` can also redirect writes outside the
checkout when discarding changes. Shared Boxa profiles and logins include
agent history.
Lab disables Git hooks and filesystem monitors in its process environment.
Other Git extensions, host providers, project scripts, MCP and T3 can have host
capabilities. Worktrees outside the registered checkout are not supported.
An offline Boxa never falls back to running the agent on WSL.

## Local services

- `launch.py --json` starts the lab without opening the browser. `--pair`
  prints a private one-time link valid for two minutes. `--stop` stops the
  lab server and its helpers. Use it when idle. Containers keep running.
- The lab uses a private copy of pinned T3 v0.1.18 under
  `~/.local/state/boxa/t3-host-lab`. A hash-checked import map substitutes
  the private ChatView module. The original release stays unchanged.
  Node.js 22+ is required. Initial startup needs no demo Projects or database.
- A new T3 release migrates the Lab database in place. Before the first start
  on another release, Lab copies the stopped data to
  `data-before-<version>-<time>` next to `data`. See
  [Moving the Lab to a new T3](../../docs/t3.md#moving-the-lab-to-a-new-t3).
- The loopback picker on port 39831 has a separate browser origin, local
  session and single-use launch tickets. Only opaque IDs from the existing
  Boxa catalog are accepted. It uses T3 project add and authenticated
  settings RPCs with a short-lived session. The data directory, routes,
  settings and logs are private. Do not share links or login material.
- Each Boxa has its own Codex and Claude instance keyed by the registered
  path, with global enablement off and project overrides on. Codex may
  start in the server directory and serve multiple threads. Wrappers bind
  each process to its assigned Boxa. Legacy unscoped providers are disabled.
- The WSL server gets one private `powershell.exe` adapter for T3's
  [sleep inhibitor](../../docs/t3.md#keep-awake-during-work). On a T3 upgrade,
  check the exact WSL arguments in `background/KeepAwake.ts`, the success
  acknowledgement and release on stdin EOF. Only the sleep request uses
  PowerShell. The pinned **Reveal** payload is parsed as data for Explorer.
  An unknown invocation exits 64. Verify the WSL folder and file arguments
  in `process/externalLauncher.ts` on upgrade. The same private directory
  holds adapters for [Windows editors](../../docs/t3.md#opening-a-project-on-windows).
  No Windows directory joins the trusted executable search path.
- The picker supplements T3's sleep request for background subagents
  and live Job workers. Verify the read-only projection in `lab_activity.py`
  on a T3 upgrade. The fixed Windows helper owns only the daemon process
  it starts in terminal mode. See [Keep awake during work](../../docs/t3.md#keep-awake-during-work).
- T3's internal MCP endpoint runs on WSL loopback. The Boxa launcher
  omits the reserved `t3-code` and `t3-code-direct` entries from Codex
  thread start, resume and fork requests and from Claude SDK startup and
  server updates. HOST WSL keeps them. Boxa Jobs and project MCP profiles
  are independent. After updating, restart the Lab when idle to replace
  long-lived provider processes. Check both transports on T3 upgrades.
- The watcher uses T3's read-only SQLite projection to map committed
  attachment IDs to one project. Pending, ambiguous and unknown IDs stay
  private. Containers get per-project copies over Docker exec at the path
  supplied by T3. These copies are writable by the container user and
  visible to threads of the same project. Changes to them do not update
  the originals. Synchronization is asynchronous. Reopening from the
  picker requests a new sync after container replacement. Check
  `exports.log`, `picker.log` and `server.log` for problems.

## Web client

`web_hooks.py` changes a private copy of the compiled client. With
`boxa t3 --lab-client` the owner can choose the one built from source instead
([user docs](../../docs/t3.md#choosing-the-web-client), [its code](../t3-client/README.md)).
`launch.py` then starts the server in `web-client/` and writes the preferences into
its page. The picker and all other host parts serve both.

## Checks

From this directory use `python3 -IB test_lab.py`, `python3 -IB test_scratch.py`,
`python3 -IB test_wake.py`, `node test_wake.cjs`, `node test_ready.cjs`,
`python3 -IB test_controls.py`, `python3 -IB test_stopping.py`,
`python3 -Bm unittest test_exit_lab`,
`python3 -IB test_worktrees.py`,
`python3 -IB test_lab_mcp.py`, `python3 -IB test_routing.py`, `node test_history.cjs`, `node test_register.cjs`
and `node test_picker.cjs` for local checks without a browser.
`python3 -IB test_client.py` patches and runs the real pinned client. It reads
the cached release, or the unpacked one in `T3_RELEASE`, and skips without it.
Run it on every T3 upgrade.
On Windows run `powershell.exe -NoProfile -File .\test_chrome.ps1` to check
private launch files and command arguments with a stand-in for Chrome.
`node check-routing.cjs` checks registered providers in local settings
without calling agents. For a live test pass explicit, unique Project names
to `python3 -IB smoke.py`. It can start those Boxas, import recent history
and create blank threads. It opens each selection twice and checks the IDs.
Neither check sends prompts.
