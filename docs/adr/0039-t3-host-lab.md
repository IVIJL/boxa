# ADR 0039 — Opt-in host T3 Lab and project wake on web send

- **Status:** proposed
- **Date** 2026-12-21
- **Related** ADR 0002, 0003, 0004, 0005, 0010, 0014, 0017, 0021, 0025, 0028, 0035, 0036

## Context

The original T3 server runs in each Project Container. A single host
server can keep history available while Containers are stopped and use
the host's Git setup. A provider process can be started for discovery
before a user sends a message. Using process startup as the wake signal
would also start inactive Projects and their opted-in Compose projects.

## Proposed decision

Keep the host Lab explicit and separate from the existing launcher.
Use a private, version-pinned client with a checked import map. Verify the
upstream HTML and ChatView digests and each replacement point. Abort the
installation on a mismatch. Review the upstream send path on every upgrade.

In T3 0.1.18, omit T3's reserved `t3-code` and `t3-code-direct` MCP
registrations before starting a Boxa provider or passing it thread settings.
The endpoint is on host loopback. T3 relays the owner's signed-in HTTP
servers and, since 0.1.18, command servers through the same endpoint with
the thread's bearer, under the names the owner chose. Omit every server
that points there. Leave HOST WSL, other MCP servers and
the Container profile from ADR 0028 alone. Do not bridge the host API into
the Container. Recheck Codex thread configuration and Claude SDK startup
and server updates on each upgrade. This addresses an unavailable service.
The filter is not an authorization boundary for cross-thread operations.

The Lab web origin may ask the picker origin to prepare a registered
Project. The bridge checks its direct parent and origin. Only the picker
origin holds the picker session. The picker requires its exact loopback
Host, Origin, JSON content type and session. The wake body contains a T3
environment ID, T3 project ID, provider instance ID and bounded model slug.
It has no path,
command, prompt, attachment, provider config or host execution switch.

The picker accepts its launcher session or a full local T3 browser session
for this Lab. Rotate the independent launcher session on each picker start.
Revoking T3 access alone does not revoke that session while the picker runs.
On a missing or stale launcher login, the picker checks the
environment ID and then verifies only the matching loopback session cookie
against the fixed T3 session endpoint over the same connection. Require the
full grant issued by the pinned launcher. A restricted client, a bearer token
or an unauthenticated localhost request cannot use this path. Verify every
fallback request before dispatch. Never persist the cookie or return a picker
credential through this path. Keep the existing origin and header checks.

Intersect the canonical Project keys from the stored routes, T3 database
and host catalog. Require a matching enabled project override, disabled
global instance, expected driver and fixed wrapper path. Reject manual
and automatic mounts overlapping the active host launcher, trusted bin
directories, installed copy, runtime cache or Lab and launcher state.
Reuse Boxa naming, startup, mount and Container identity checks. Run the
standard in-Container Agent launch wrappers as node. No new firewall rule,
host Docker socket mount, shared config file or credential is needed.
Only a previously enabled per-Project Compose preference starts services.
Use one path-scoped registration and attachment delivery mechanism for
all Projects. Disable unscoped legacy instances and preserve archived
threads. Additional launcher checkouts belong in the host-only
`protectedCheckouts` list. On startup timeout or Ctrl-C, terminate the
launcher's process group before releasing its lock. A Docker daemon may
still finish work it already accepted. Reinspect the Container on the
next attempt.

Serialize startup against registration and manual controls. Keep the read
polling budget separate. A send waits up to two seconds for other mutations.
Allow the active web client to request a read-only catalog check for running
Containers with one short-lived session. It carries no draft or selection.
When the picker opens an existing Project and starts its Container,
invalidate both cached provider checks even if Docker reused the same ID.
On send, refresh only the chosen provider after startup, replacement or
a discovery miss.
Verify the chosen model against the actual provider catalog.
Confirm the current Container ID before returning. Reuse a recent check
for up to 60 seconds for the same provider, model and Container. The normal T3
composer retains responsibility for authorizing and sending the message.
Abort when the route, draft, permissions or selected model change while
waiting. Do not retry sends or fall back to a host provider on error.

Support T3's **No project** chats only through the optional native HOST
providers. Match the launch directory to a direct child of the Lab's
canonical scratch root and to an active thread's exact worktree in the
local T3 projection. A directory name alone cannot authorize a launch.
On startup, scope the choices to the scratch project ID. Keep the global
instances disabled. Preserve explicit HOST opt-outs and the Supervised
default. Never register the scratch root as a Boxa Project, wake a Container
for it, or use HOST as a fallback for a Boxa instance.

Store defaults in the host's private Lab directory as an elective step
under ADR 0017. Seed T3's own visual preferences in each browser. Keep
server and import defaults Supervised. Resolve the individual web send's
mode after T3 resolves the effective provider. Apply Full access only to
registered Boxa routes for the local environment and Project. Default
offerHost to false on new installations. Start HOST in Supervised unless the owner explicitly
opts into a web composer default of Auto in private `desktop.json`.
Apply the default only to a supported HOST WSL provider for a single
agent in a registered local Project listed by the picker. Recheck that
binding on send. Keep manual Auto in page memory, bound to the exact
environment, Project, thread and provider. Never grant it from a draft,
browser storage or thread history. Session storage can only lower the
configured default to Supervised for that tab and scope. Block Full
access and Auto-accept edits on HOST in both web controls and the send
gate. Keep multi-model sends, server and import defaults Supervised.
Install a per-user shortcut for the elective Lab. Prefer a Chrome app window
on fresh desktop installs when available. Preserve existing choices across
reinstalls, updates and headless repairs. The shortcut always launches Boxa.
On Windows set the shortcut's AppUserModelID to match Chrome's file app and
Default profile. On Linux install an XDG launcher and offer an optional
Desktop entry. Use the checked T3 release for both icons.

Use T3's own work detection and sleep preference. On WSL, the server resolves
`powershell.exe` through a private directory shared with the Lab's Windows
editor adapters. Only the pinned sleep request may reach PowerShell.
Execute fixed code with Windows
PowerShell at a fixed path and acknowledge only a successful sleep request.
Closing stdin ends the hold. Do not pass through arbitrary scripts or add
Windows directories to the trusted path. Provider launchers rebuild their
normal environment. Review the adapter when the pinned T3 release changes.

T3 0.1.16 can finish a parent run and publish an empty background queue
while a provider-native subagent continues. Keep the upstream request.
The single Lab picker supplements it with a read-only check for fresh
running subagents and an independent check for active Job workers.
Expire silent subagent records after 15 minutes. A live worker remains
evidence even then. Check only a fixed argument prefix inside the Container
as node. No command, source path or prompt crosses into the host response.
Recheck on confirmed shutdown. Changes to the T3 projection schema and
the Job worker invocation require a review of these checks.

Respect the T3 preference. Reuse an opted-in Keep-awake daemon and start
one only in terminal mode. Use a private session and a bounded lease.
Retain the exact child process handle for cleanup. Never stop a daemon
using a name, PID file, port owner or client-supplied identity. A private
helper monitors the picker's input pipe on both WSL and native Linux.
Confirmed shutdown releases the daemon once the Boxas have stopped.
Preserve service for an open WezTerm GUI, including one launched later.
When a terminal closes or the picker disappears, allow leases to drain.
No change to the server's allowed PowerShell invocations, relay, firewall
or tray. Keep a direct platform fallback for installs without the daemon.

Use the stock local T3 editor menu. On WSL expose only the detected
Explorer, VS Code and Zed launchers in the private server directory.
Validate the resolved target against the registered Project roots at
click time. Pass paths as arguments to fixed Windows programs. For T3's
encoded Reveal request, extract the path only from the pinned template
and ask Explorer to select it. Never forward the script or launch a file
through its default association. These actions run outside the Container.
Review editor arguments and the Reveal template on T3 upgrades.

Offer WezTerm as a separate user action in the authenticated picker on
local WSL. The picker takes a catalog ID. The thread shortcut instead sends
environment and Project IDs and, for persisted threads, the thread ID.
Match these against the local Lab and its Project routes. Check persisted
thread membership in the projection. Bind drafts to the committed ChatView
and discard pending opens on navigation. A fresh embedded terminal uses
the same check. Offer to start a stopped Boxa with the usual Compose
preference only on explicit confirmation. Require a registered
Project and a running, verified Container. Start a fixed pane helper in
the distribution's WezTerm domain with the catalog ID and full Container
ID. Recheck both before attaching an interactive zsh as node. Never
accept a command, working directory or executable from the web request.
The pane must not fall back to a host shell or start a stopped Container.

After a confirmed terminal start, request a fresh catalog for the running
Project's Boxa instances through the browser's existing T3 provider action.
Limit this to the routes reported by the local picker. Never refresh HOST
instances from this path. Show a temporary status during discovery, then
restore T3's own result even on failure. Keep the send preflight independent.

For the chat code block arrow, the outer PTY opening does not imply the
inner shell accepts input. Wait for ZLE to enable bracketed paste using the
local T3 terminal snapshot or its read-only observation stream. Check the
thread, terminal process and session generation. Cancel on timeout, a
changed view or a closed terminal. Leave the actual write to T3, once.
Do not relay commands or terminal output through the picker. Review both
pinned web modules on upgrade.

Pass the one-use picker ticket to Windows through stdin. On either platform,
Chrome app mode uses a private local redirect and its own profile. Keep the
ticket out of the browser command line. Never enable remote debugging on the
user's app window. The separate profile does not provide the OS isolation of
ADR 0010. Seed `enableAgentBrowserAccess` to false only when creating
the Lab's first settings file. Leave later global and Project choices to the
T3 GUI, including resets to upstream defaults. Never reapply this seed to an
existing settings file. This choice is independent of Boxa's Agent-browser.
Native policies can impose stricter limits. The web default cannot police
other authenticated clients, the host terminal or direct API access.
Save any prior global fallback selection outside the active T3 settings.
Automatic fallback can cross both a Project and a HOST boundary.

In the Lab process tree, set Git's hooks path to /dev/null, disable
fsmonitor and automatic submodule recursion, and prohibit the ext
transport. Build the child PATH from host tool directories. Under ADRs
0003 and 0025 a writable checkout must not be trusted as a source of
host hooks. A trusted host Git invocation over that checkout is still a
separate trust decision. Keep host push and merge for trusted Projects only.
Warn in the picker that a Boxa agent can run host code through Git.
Examples include filters, textconv, SSH commands, credential helpers,
custom merge drivers and signing programs (`gpg.program`). Even without
running a helper, `core.worktree` can redirect Git writes outside the
Project when a user discards changes. Shared profile settings and host
scripts can also run code outside the Container. Host Git can skip
commit checks formerly enforced by hooks. The original Container-hosted
T3 remains available for a narrower trust boundary.

Worktree inspection accepts a catalog ID through the authenticated picker
only. Verify the running Container by its ID, mount and identity. Run a
fixed reader as node inside that Container. Keep repository filters and
filesystem walks off the host. Never treat a path returned by Git as a host
target. The picker exposes no worktree removal or Compose action for a
linked checkout. Session instructions cover cleanup of owned worktrees.

Stop only what the person confirmed: a full Container ID and its exact start time
(2026-12-29, seventh amendment of ADR 0035). The browser sends the action, the
catalog ID and the token, and the server reads everything else again. Stop three
Projects at the same time at most, each with its own limit of 480 s. "Zastavit
všechny" and "Ukončit T3 a Boxy" go on after a problem of one Project. The quit then
leaves the Lab and the window open. It takes no further Project once T3 or a Job is busy
again, because that is about the whole quit. Clean up Traefik and DNS once,
after all of them. A result that is missing or not certain is never a success, and no
Restart starts after it. Show the course from a record in memory that has only the
Lab's own texts, numbers, catalog names and verified IDs. Do not query Docker for it.

A Boxa Job can run without a run in T3. A stop, a restart and "Zastavit všechny" ask
for one in each target when they build the preview, again with the confirmation, and a
last time under the lock of the Container before the CLI run. The state is part of the
signed preview. A Job that the person saw and confirmed ends with the Boxa. A Job that
the preview did not show leaves this Boxa as it is. The quit refuses with any Job. The
list never asks, and a stop of the Compose stack does not either, because the Boxa goes
on. A state that cannot be verified is named in the preview, and the button of the
confirmation says that the Boxa stops without it. A state that gets lost only after the
confirmation opens the recovery below, except in a quit that has not begun, which asks
for a new confirmation. A Restart still leaves a Boxa without a verified state alone.

Finish a stuck shutdown in the same panel (2026-12-29, eleventh amendment of ADR 0035).
It is for a stop, "Zastavit všechny" and the quit, which the person confirmed with a
text that names the countdown, the forced end and what can be lost. The Lab has the
countdown of 120 s and takes the choices "Znovu ověřit", "Zastavit nouzově teď" and
"Zrušit vypnutí" from every open page with the login of the picker. A page only shows
the time. A choice names the operation and the window with the random numbers of the
server, so one from an older page does nothing. The quit still ends the Lab, then
Keep-awake, then the window, and only when the end of each Boxa is confirmed and the
checks for work, Containers and the server pass again. No MCP tool, no provider tool and
no wake or sleep path leads to it. A Restart, the Compose stack, power events, a closed
tab and a new start never open it.

An access that Agent-browser left open on the host is a notice of its own in the panel. It
is kept in `browser-cleanup.json` in the state directory of the Lab until a person
acknowledges it. After a quit with such a notice the window stays open.

This replaces here: that the quit takes no further Project after the first problem, that
a state of Jobs that cannot be verified refuses a stop and a quit, and that the limit of
a run is always 480 s. A run that says that it can take longer gets that time, except
for a Restart.

Take a confirmation only from a page whose dialog has the text of today (2026-12-29,
amendment of this ADR). The page has its own number for the version of its dialog, and
never takes it from the server. It sends it with the confirmation of a stop, a Restart,
"Zastavit všechny" and the quit, together with the seconds of the countdown that the
dialog showed. A Restart and a quit without a running Boxa have no countdown and no
seconds. The server refuses another or a missing version and other or missing seconds
with a text that asks to load the page again, before a stop, a countdown, a record or any
change. The refusal does not use up the preview. The seconds are also part of what the
token of a stop is signed for. All checks from before stay, and nothing turns this one
off. Raise the number in `controls.py` and `picker.js` together when the dialog says
something new that a person agrees to. This is no proof of a person, because a process of
the same user can send the fields too. It ties the consent to a page that has the text.

This replaces here: that a page from before an update could still confirm a stop, a
Restart, "Zastavit všechny" and the quit with a dialog that had no word about the
countdown, the forced end or the state of Jobs. Until now this document only asked to
load such a page again.

## Consequences and review boundaries

- Docker has no stop on a condition. A Container that is started again between the
  last check of the CLI and its stop is stopped. The end of a client does not cancel
  a request that the engine already has.
- A quit asks for new work in T3 at its start, before each stop, right before a forced
  stop and before the end of the Lab. It does not watch it during a countdown.
- The countdown and the running operation are only in memory. A Lab that ends during a
  countdown sends nothing more, and its next start knows nothing about it. During an
  operation the picker refuses other actions as busy, as before. A countdown makes that
  longer.
- A page that was loaded before an update of the Lab does not know the recovery. It has
  neither its text nor its buttons until it is loaded again. Since the amendment above it
  cannot confirm a stop, a Restart, "Zastavit všechny" or the quit either. It can still
  stop a Compose stack.
- The check compares two numbers. When the text changes and nobody raises them, it does
  not notice. A Lab that was not restarted after an update gives the new page from disk
  but has the old checks. It refuses these confirmations with a less fitting text until
  it is restarted.
- The Job check is only yes or no. It does not notice that one running Job was replaced
  by another without a gap. A Job that starts between the last check and the start of
  the CLI run is not seen. Job identities are not recorded for this.
- This is a trusted host application. T3, Git, host-side project scripts,
  shared agent profiles and optional host providers have host capabilities.
  Keep the launcher and its state outside agent-writable workspaces. The
  picker and the host T3 origin belong to one local user. A compromised
  application on either trusted origin is outside this isolation boundary.
- A web send is an application event. It does not prove a human gesture.
  Opening the picker explicitly may still launch a Container. Other clients,
  background automations and multi-model dispatch need manual startup.
- The view reports sleep only for registered providers when the picker
  confirms a stopped Project. Provider settings and diagnostics retain
  native failures. Disabling providers removed the Codex model catalog in
  testing and could change provider selection.
- The browser and Docker state can change after the final check. Routing
  revalidates the Container when launching the Agent. A stop can fail a
  turn. A failed preparation can leave a newly started Container running.
- Test browser behavior and review the private client changes and shared
  host boundary before enabling wider deployment. The original Container
  launcher remains available with its own database.
