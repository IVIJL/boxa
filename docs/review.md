# Host review of proposed changes

> **Status: proposed, not enabled.** This is the review flow of
> [ADR 0040](adr/0040-protected-changes-in-a-shared-checkout.md), built for
> synthetic `file` targets (issue 03) and for the Protected store of a
> Shared checkout's Git directory, kind `git-store` (issue 04, see
> [protected-git.md](protected-git.md)). Only the Container of a Project
> whose policy entry has a `git-store` target mounts its review outbox
> (issue 13). The launcher starts `boxa review serve` while such a
> Container runs (issue 14, see [When the server runs](#when-the-server-runs)).
> Profile files come in later issues.

An agent in a **Container** proposes a change to a target the host policy
names. The host notifies you. You read the diff, then approve or reject
exactly the version shown. Nothing changes until you approve. T3 is not
involved. There are two complete ways with the same checks:

- **in a browser**, in a session that only the link of a notification or a host
  command can start ([below](#the-browser-session)),
- **in a terminal alone**, for example over SSH, with a typed `yes`
  ([below](#in-a-terminal-alone)).

## Commands

On the host:

```
boxa review serve [--port N] [--no-notify] [--until-idle]
                                             run the review service (foreground)
boxa review status                           does the server run, how many protected
                                             Containers run, how many proposals wait
boxa review list                             list pending proposals, waiting Git commands and
                                             rebase states that would run a program
boxa review open [ID]                        authorize a fresh browser session and open the
                                             list, a proposal, a waiting Git command or a rebase
                                             state
boxa review show [ID]                        print a proposal, a decision, a waiting Git command or
                                             a rebase state in full; without an ID the one that
                                             waits, or the list
boxa review approve|reject ID                decide a proposal, after a `yes` on the terminal
boxa review history                          the decisions of the last 30 days
boxa review restore ID                       show what going back to the version before a change
                                             would do, ask for `yes`, and restore it
boxa review agree|reject|abort ID            decide a waiting Git command, after a `yes` on the
                                             terminal
boxa review remove|abort|keep ID             the same for a rebase state
boxa review channel PROJECT_PATH             create and print a Project's outbox directory
boxa review check                            validate the policy and state location
boxa review git-layout ACTION PROJECT_PATH   convert, check, revert or print the mounts
                                             of a Shared checkout's Git layout
boxa review git-guard install|remove|status  the root-owned wrapper that asks before
                                             `git rebase --continue` runs a program
```

Inside a Container:

```
boxa-review submit --target ID --new FILE (--base FILE | --base-sha256 HEX | --base-absent)
                   [--scope SCOPE] [--note TEXT]
boxa-review status REQUEST_ID
boxa-review git status|config|hook|helper|set-upstream ...   (see protected-git.md)
```

`submit` prints a request id. `status` prints what the host decided:
`pending`, `applied`, `rejected`, `stale` or `superseded`, or `invalid` with
a reason. A named safe Git operation is `applied` at once or `refused`. A
refusal of a Git proposal or operation carries a `detail` text that explains
it. A request that is `stale-base` was made against a version that is
no longer active; the agent must look again and resubmit.

An ID can be shortened to 4 characters or more. One that fits more than one
thing does nothing and names the matches. `approve` changes a protected file,
`agree` lets a waiting Git command run programs; each says so when it gets the
ID of the other.

## In a terminal alone

`boxa review show`, `approve`, `reject` and `restore` print everything the page
shows (issue 19): the effect, target, destination, Project and scope, the
agent's note, labelled as such, and the whole diff, however long it is. They
need no browser, no notification and no review server. Without a server no new
proposal arrives, and `boxa review list` says so.

- **The question.** `approve`, `reject` and `restore` repeat the effect, the
  destination and the scope below the diff and ask. Only `yes`, in any letter
  case, goes on. Another answer, an empty one, Ctrl-C and the end of input
  decide nothing and exit with 1. The answer comes from the terminal itself, so
  `yes yes | boxa review approve ID` does not answer. Without a terminal, or
  with the output sent somewhere else, nothing is asked and nothing is decided.
  No option and no environment variable answers.
- **What it decides.** Exactly the version printed above the question. When the
  proposal was replaced or decided, or its target changed while the question
  waited, nothing is applied and the text says why. Of a browser and a
  terminal, or of two terminals, one decides.
- **Characters.** The rules are [those of the page](#the-browser-session). What
  is spelled out stands in `<` and `>`, for example `<\r>`, in reverse video.
  Text that only looks like such a mark has its `<` spelled out as `<\x3c>`. A
  tab is written as `<\t>`, because a terminal shows it like spaces. A row that
  is longer than the terminal is wide goes on after `<wrapped>`, so its rest
  cannot pass for a row of its own. No text of a Container reaches the terminal
  as a control sequence.
- **Secrets.** A pending [secret-bearing](#history-and-restore) proposal is
  printed after a line that says so. Its text stays in the scrollback of the
  terminal. After the decision no command prints it.
- **The limit.** An agent that runs on the host as your user can open a
  terminal and type `yes`, as it can change the files directly. That is outside
  the Container boundary, and a password or PIN would not reliably stop it. A
  Container cannot decide: it has no access to the review state.

## A Git command that waits for you

A guarded `git rebase --continue` or `git cherry-pick --continue` without a
terminal, for example from an editor, waits when the state would run a program
(issue 18). It says on standard output how to decide, and on standard error only
what happened. Its page and `boxa review show` show the same. Agree, Reject and
Abort are in both, and the terminal way needs no browser, no notification and
no server. What each does, what is compared and how a request ends are in
[protected-git.md](protected-git.md#deciding-without-the-terminal-of-the-command).

This is not a proposal: nothing is kept in History, and the agent has no part
in it.

## A rebase state that would run a program

A Container can write rebase or cherry-pick state that runs a program when you
continue. The server finds it before anybody does (issue 20). Its page and
`boxa review show` list everything that would run. Remove, Abort and Keep are
in both, see
[protected-git.md](protected-git.md#resolving-the-state-before-anybody-continues-it).

## When the server runs

The launcher (`boxa`, T3 included) starts `boxa review serve --until-idle`
in the background when a Container starts or is attached, a protected
Container runs and no server runs yet. A protected Container is one the
launcher created with the label `boxa.git-protection=1` (a Project with a
`git-store` target). The label is set on the host engine at creation; a
Container cannot change it. There is no systemd service.

- The server runs detached from the launcher: in its own session, without
  a terminal, with its output in `~/.local/state/boxa/review/server.log`
  (the previous run's log is kept as `server.log.1`). Closing the terminal
  or T3 does not end it.
- Exactly one server runs per state directory. The running server holds
  `server.lock`; starting and ending take `lifecycle.lock`, so two
  launchers at the same moment start one server, and a lock file or
  `server.json` left by a crashed server does not count.
- The [Git guard](protected-git.md#deciding-without-the-terminal-of-the-command)
  starts the server the same way when a Git command waits and none runs.
- Every 5 seconds the server asks the host engine for running Containers
  with that label (`docker ps`). When none runs any more and no Git command
  waits, it ends by itself. This also covers a Container ended by `docker stop`, a crash or
  a WSL shutdown, not only `boxa stop`. When `docker ps` fails three times
  in a row the server ends as well. Pending proposals stay and the next
  server announces them again.
- After a WSL restart or a server crash while a protected Container still
  runs, **no proposal and no rebase warning is delivered until the next
  launcher run**: the next `boxa` start or attach of any Project starts the
  server again, and so does opening any Project in T3 or T3 Lab, also one
  whose Container already runs. A new agent session in an open Project does
  not. `boxa review status` shows the missing server and exits with 1; start it by hand with
  `boxa review serve`.
- A failed start never stops the Container. The launcher prints that
  proposed changes and rebase warnings are not delivered and names
  `boxa review serve`.
- A server you start by hand with `boxa review serve` runs in the
  foreground until you stop it; it does not end with the last Container.
- Without a policy file the launcher starts no process for this.

## Policy

`~/.config/boxa/review/policy.json`, owned by you, not group or world
writable, never a symlink:

```json
{
  "schema": "boxa.review.policy/1",
  "projects": [
    {
      "key": "/home/me/Projekty/app",
      "targets": [
        {
          "id": "fixture-note",
          "kind": "file",
          "path": "/home/me/review-fixture/note.conf",
          "effect": "Replace the fixture note",
          "scopes": ["project"],
          "secret": false,
          "max_bytes": 65536
        }
      ]
    }
  ]
}
```

- `key` is the **Project key**, the normalized absolute host path.
- A request names only `id`. The path, the effect text, the allowed scopes
  and the secret flag come from this file.
- `scopes` lists what a proposal may ask for: `project`, `all-containers`,
  `all-containers-and-host`. The first one is the default.
- Kind `file` refuses profile, shell startup, Git configuration and `.git`
  paths. It is for synthetic fixtures.
- Kind `git-store` names `<project key>/.git/boxa-protected`. A request then
  names one member of it, and the optional `operations` list allows the
  automatic `set-upstream`. See [protected-git.md](protected-git.md).

## Where things live

| Path | Content | Visible to a Container |
| --- | --- | --- |
| `~/.config/boxa/review/policy.json` | policy | no |
| `~/.local/state/boxa/review/` (0700) | proposals, snapshots, history, apply journals, launch tickets, server lock and log, which rebase states were announced and are kept (`danger.json`) | no |
| `~/.local/state/boxa/review-inbox/<channel>/` | one Project's outbox and status files | yes, that Project's only (mounted for a Project with a `git-store` target) |

The channel name is derived from the Project key. The host takes the Project
from the channel a request arrived in, never from the request. The service
refuses to start when the state directory, the inbox or the policy overlaps a
Project root, a profile directory (`~/.claude`, `~/.codex`, `~/.agents`) or
another directory Boxa mounts into Containers.

## What a request may contain

Schema `boxa.review.request/1`: a request id, a target id, the base it was
made against (SHA-256 or "absent"), the proposed bytes and an optional scope
and note. At most 256 KiB, UTF-8 text content only, at most the target's
`max_bytes`. Unknown keys, duplicate keys, host paths, Project keys and
commands are refused. Symlinks, FIFOs and directories in the outbox are
refused without being followed. The note is shown escaped and labelled as
written by the agent. The host keeps the note only while the proposal is
pending and drops it at any decision, so history never holds it. A refused
request gets a reason code; it never gets content from the host.

## Notifications and opening a diff

One notification per new pending proposal. A repeated identical submission
adds none. Three or more at once become one summary. The text starts with the
terminal command, `boxa review show` or `boxa review list`, then names the
effect, the target id and the Project; long ones are cut. The text never contains
content, the agent's note or a credential.

A waiting Git command gets one notification of its own. It names the operation,
the Project and the number of programs, nothing the agent wrote. Its first
line is the `boxa review show` command.

The server also sends a DANGER notification when the rebase to-do of a
Project in the policy contains lines that run a program, or its rebase or
cherry-pick state names a merge strategy that runs a program, because the
Container can write that state and host Git runs them on `git rebase --continue` or
`git cherry-pick --continue`. See
[Rebase state](protected-git.md#rebase-state-reported-not-blocked). The text also
says whether plain `git` is guarded on this host, see
[The Git guard](protected-git.md#the-git-guard).

**The link** is the same for all three. It is a **launch link**: it starts a
session once and opens the page of the proposal, the Git command or the state, so
a click needs no `boxa review open` first. The link of a summary opens the list.
It decides nothing: Approve and every other decision still need the session, its
anti-forgery token and the digest of what was shown ([below](#the-browser-session)).

- **How long it is valid.** Until it is used, or until what it announced does not
  wait any more: decided in the browser or in a terminal, replaced, stale or
  gone. The server sees that at its next look, about a second later; until then
  the link opens a page that has nothing to decide. The link of a summary ends with the
  last thing that summary announced. There is no time limit, but every link ends
  with the server.
- **A new link.** When the link was used, no browser session is left and the thing
  still waits, a new notification with a new link takes the place of the old one
  and pops up. That needs a click first, so it does not repeat by itself.
- **The exposure.** The link is a credential as long as it is valid, and a proposal
  can wait for days. Windows keeps it in the notification of your user, and any
  Windows process of that user can read it there. On macOS it is also in the
  arguments of `terminal-notifier` while that runs. Whoever has it can start one
  session and decide in it, as with a launch URL that is read in time. Your own
  click then says that the link was used already. The link is not in the server's
  log, and Boxa stores only its hash. A Container and the Agent-browser do not see
  it.

What a click does on each desktop:

- **WSL2**: a Windows toast. A click opens the link in the Windows
  default browser. When `powershell.exe` is not on `PATH`, as in T3 or the server the launcher starts, Boxa asks `wslpath` for the
  System32 location of PowerShell, so an automount root other than `/mnt/`
  works.
- **Linux**: `notify-send` with a default action. A click runs
  `boxa review open <id>`, which authorizes a fresh session and opens the
  page. The launch link itself is not handed to `notify-send`.
- **macOS**: `terminal-notifier` behaves like WSL2. With only `osascript`
  the notification cannot be clicked.

Windows shows the title and four lines of a notification, its notification
centre less. So these notifications are short and start with the terminal
command: "Click, or run: boxa review show" when a click opens the page, "In a
terminal: boxa review show" when it opens nothing. The command needs no ID,
because a notification cannot be copied from: it shows the one thing that waits,
or the list when there are more. A state you keep does not count. Three or more
states at once give one notification that names `boxa review list`. Long Project
names are cut.

If no backend can deliver a notification, the server logs that and points to
`boxa review list`. For a proposal and a rebase state the link of that notification
ends at once, and the server tries again after a minute.

### Old notifications

A link leads to one running server, so Boxa takes notifications back when they
lead nowhere:

- **WSL2**: a toast goes away when its proposal, Git command or rebase state is
  decided or gone, and all of them when the server ends. A rebase state and a
  Git command that still wait then keep a notification without a click that
  names the terminal command. It is in the notification centre and does not pop
  up again. A new toast for the same thing takes the place of the old one.
- **Linux**: a click asks for the server that runs then, so it does not depend
  on the old one. When it cannot open the page, a second notification says why.
  Old notifications are not removed. The warning the launcher sends when no
  server runs has no click.
- **macOS** with `terminal-notifier`: replaced and removed one by one, not all
  at the end of the server.

A server that ends sends no link any more, and waits up to 40 seconds for a
notification that is being sent before it takes them back. After those 40
seconds it also starts no notification without a click. What was not sent, the
next server announces.

A server that is killed (`kill -9`, a crash, the end of its terminal) cannot do
that itself. A small process that it starts next to it (`scripts/review/watch.py`)
waits for its end and then does the same in its place, with one difference: on
WSL2 the notification without a click pops up again. The replacement takes the
old one off the screen, and somebody who was away would not learn of it. So one
that you had already dismissed also comes back once. While holding the server's
lock it first takes `sender.lock`, waiting up to 30 seconds for any PowerShell
sender left behind. The next server takes that lock too, even if both the old
server and watcher were killed; this wait does not delay readiness. Both pass
the lock to their senders and go on after 30 seconds even if it is still held. The
whole takeover gets 40 seconds to start desktop calls, including that wait; a
call already started can take another 30 seconds. What was not sent, the next
server announces. It does not start a new server; the next `boxa` start or attach
does, and until then `boxa review list` and `boxa review show` work without one.
A server that starts while this process holds `server.lock` waits for it.
With `--no-notify` there is no such process or sender-lock wait.

The limit: what ends both at once, such as `wsl --shutdown`, removes nothing,
and until the replacement after a kill the old link is still there. A click on
such a toast ends in the browser's connection error, and Windows removes the toast.
`boxa review show` still shows what waits. The next server replaces the
notifications of what is still there and removes those of rebase states and Git
commands that ended. An address that can always answer would need a permanent
service, and there is none.

A link that was used or has ended opens a page that says which it is, and
leads to what waits now. In a browser that still has its session it opens its
page again.

When no notification can be clicked, `boxa review list`, `boxa review show`
and `boxa review open` reach every pending proposal. Opening a page never
approves anything. Pending proposals survive a restart of
`boxa review serve`; after a restart it announces them once more.

**Verified on a host:** WSL2 in NAT mode, with a real Windows toast, its
click, the default-browser launch, and Approve, Restore and Reject in a
Firefox-based browser and in Edge. Since 2026-12-25 also the page of a rebase
state from the notification, a server the launcher starts (from a terminal and
from T3, racing launchers, a crash, the end with the last Container), and replacing and removing toasts, also after
`kill -9` of the server. Since 2026-12-27 also proposals from a real boxa Container
through its mounted outbox, decided and restored in a terminal alone.

The launcher sends the same DANGER notification when a protected Container
starts without a terminal (T3), unless the server did, and it opens the same
page; on a terminal it prints the `DANGER` block.

**Not verified:** the link of a proposal's notification from a real toast, a review
over a real SSH login, the replacement
after a kill with real Windows notifications,
WSL mirrored mode, native Linux with `notify-send`, macOS,
and `wslpath` with a changed automount root on a real WSL. These are tested in
a Container only, with real processes and a stand-in for the host engine
and for `wslpath`.

## The browser session

- The server binds `127.0.0.1` on an ephemeral port and answers only
  requests with `Host: 127.0.0.1:<port>`.
- `boxa review open` writes the hash of a single-use secret into the state
  directory and opens `http://127.0.0.1:<port>/auth/<secret>`. The secret is
  valid for two minutes, once, and only for the running server instance. It
  is never printed or logged. [The link of a notification](#notifications-and-opening-a-diff)
  holds such a secret for its page, valid as long as what it announced waits. The
  hash of a used or ended one stays, with the page it led to, until the server
  ends. It opens nothing.
- Every page lives below a random root per server instance,
  `/r/<16 hex>/`. The server answers the launch with a session cookie:
  `HttpOnly`, `SameSite=Strict`, named after the server instance, with
  `Path` set to that root. Sessions live in memory: idle 30 minutes, at most
  8 hours, gone on restart.
- Approve, reject, restore and the decisions on a waiting Git command and on a
  rebase state are POST only. Each needs an anti-forgery token bound to the
  session, the proposal, request or state and the displayed digest, and
  `Origin: http://127.0.0.1:<port>`.
- Pages are server-rendered with every value escaped, no script and no
  external resource, `Content-Security-Policy: default-src 'none'` with a
  nonce for the one stylesheet, `Cache-Control: no-store` and
  `X-Frame-Options: DENY`.
- `Referrer-Policy` is `same-origin`. With `no-referrer` a browser sends
  `Origin: null` with every form, and the server refuses that Origin, so
  no decision could be made.
- The diff shows only printable ASCII and the tab unmarked, but spells out
  spaces and tabs at the end of a line. It lists any
  other letter, digit or symbol by code point after the line, for example
  `non-ASCII: U+00E9`. It spells out carriage returns, control and format
  characters, combining marks, invalid bytes and a missing final newline
  in place. Two different versions never render alike.

The Agent-browser ([ADR 0010](adr/0010-agent-browser-host-broker-and-proxy.md))
reaches host loopback. It still cannot decide: it runs as another OS user
(on macOS inside a seatbelt profile) that cannot read the 0700 state
directory, it never receives a launch URL, and it does not share the default
browser's cookies. A T3 cookie or any other loopback cookie is ignored.

Limits: browsers share cookies for `127.0.0.1` across ports. The root path
keeps the browser from sending the review cookie to another local web app,
unless that app is visited under the same random root.

The launch URL appears in the host process list of the browser launch.
When the default browser is not running yet, the launched browser process
keeps the `/auth/` link in its command line for as long as it runs, after
the secret is consumed. On WSL2 any Windows process of the same user can
read it. The secret is consumed by then, or two minutes old, so a link read
this way opens nothing, and the risk is low. The link of a notification that nobody
clicked yet is the longer [exposure](#notifications-and-opening-a-diff). Containers run in their own PID
namespace and do not see the process list.

## Approval, conflicts and recovery

Approval binds a digest over the proposal id, Project key, target,
destination, scope, base and proposed bytes. The page or the terminal shows
that version.
On approval the host checks the target still holds the base, writes the
proposed bytes from its own snapshot to a temporary file in the same
directory, fsyncs, checks again and renames it over the target. A changed
target, a symlink in its place or a policy change applies nothing and marks
the proposal `stale`; the agent must submit again.

A journal records each activation. After a crash the start of
`boxa review serve`, the next decision or the next `boxa review` command that
lists, shows or decides removes a leftover temporary file and checks the
target, also while a server runs. It waits for a decision that is being made
and does not touch it. If the rename happened, the record becomes `applied`. If
not, the proposal stays pending
and needs a new approval, or becomes `stale` if the target changed
meanwhile. Rejection and no answer change nothing.

## History and restore

Decisions and the versions around each applied change are kept for 30 days,
then deleted with their snapshots. **History** and `boxa review history` list
them. An applied change can be restored to the version before it. Restore
shows a fresh diff, requires a confirmation tick, or `yes` in the terminal, and
fails if the target changed after that diff.

A change is **secret-bearing** when the policy marks its target `secret` or
its content looks like a credential (private key block, `password =`,
token prefixes, credentials in a URL). Its snapshots are deleted as soon as
it is decided, history keeps only digests, notifications never show it, and
the page and `boxa review restore` explain that restore is unavailable. While
it is pending, its diff is visible in the authorized session and with
`boxa review show` so that you can see what you approve.

## Not done yet

- The launcher mounts
  `~/.local/state/boxa/review-inbox/<channel>` at `/run/boxa-review/outbox`
  only for a Project with a `git-store` target, and the image ships
  `boxa-review` (issue 13, see
  [protected-git.md](protected-git.md#turning-it-on-for-a-project)). A
  Project with only `file` targets gets no outbox.
- Kinds `file` and `git-store`. Profile files and scope fan-out are later
  issues of ADR 0040.
