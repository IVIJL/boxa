# Boxa dashboard in the browser

Date: 2026-12-22. Status: needs grilling (`grill-with-docs`), then a PRD.
Nothing is implemented. Start with [Issue 01](issues/01-live-dashboard-design.md).

## Why

The owner's words: it is hard to see what runs and what does not, and what
was allowed and what was not. The owner wants a Boxa frontend in the browser
with a dashboard. Approval already happens in the browser (review server of
`protected-changes`), so one option is to grow the dashboard from there. Compare it with an
independent service before choosing.

## Wishes the owner stated

- One overview: what runs (Containers, Jobs, `boxa review serve`), what is
  allowed (Allowlist, Allow-for windows, protected changes) and what waits
  for a decision.
- Rebase state (issue 12 of `protected-changes`) handled in the browser, not
  in a terminal. A click on the DANGER notification opens a page for the
  Project. It shows the rebase to-do with the program lines highlighted, as
  escaped plain text.
- Actions on that page:
  - **Agree:** Boxa runs `git rebase --continue` itself right after the
    click. The owner does NOT want an extra step in a terminal.
  - **Remove the lines** from the to-do.
  - **Abort:** `git rebase --abort`, runs none of the lines.
  - The owner also wants to see the changes the agent made (the commits of
    the rebase), not only the to-do.

## Rebase and review questions for the grill

- Race on "Agree": between the click and Git reading the to-do the Container
  can write it again. Candidates: pause the Container (`docker pause`) while
  the server checks the to-do against the hash the owner saw and runs
  `--continue`, then unpause; or copy the approved to-do into place and
  compare after. Which Containers write this Project (several, an attached
  editor)?
- `--continue` can stop again (conflict, `edit`, `break`) or run the lines
  for minutes. How does the page show the result and the output?
- Identity of the host Git run: whose global config, which `PATH`, which
  terminal is missing (editor for `reword`/`squash`)?
- Where does the dashboard live: the review server (loopback, session
  bound) extended, or a new service? Auth model stays the one of ADR 0040's
  review server?
- Which existing state sources feed the dashboard (`boxa ls`, Jobs, the
  Allowlist, Allow-for windows, review store) and which are only on the
  host?
- Linux and macOS: same page, notification click opens it there too.

## Operations requested on 2026-12-22

Open a standalone Boxa web app from a host command (proposed
`boxa dashboard`) or a desktop launcher. One machine, one view. It works
without T3, including when every Project is stopped. T3 can link to it later
without a fork. Keep the two distinct controls for stopping a stack and
stopping the whole Boxa. Keep the existing CLI and the T3 Project picker working.

### Main screen

On a wide display, use one row per Project. Show the machine and Docker
connection state in the header, then filters for running, stopped and needs
attention. Include Stop all with a target count. Selecting a row opens the
Project detail without losing the list position. Keep the same filters and
actions on narrow screens. Prefer status text alongside color. Do not steal
focus, move the row under a click or scroll a paused log when events arrive.

Example flow. Start a stopped Project and its preferred stack. Watch the
services become ready. See a new DNS denial, inspect its source, then allow
only the intended scope. Return to the same log position. At the end of the
day, review the active work and stop the selected Boxas together.

### Proposed first release

Open the app and answer three questions at a glance. What is running?
What access is open and for how long? What needs my attention?

- Show a searchable list of known Projects, including stopped ones. Each row
  shows checkout, Container, Compose stack, running Jobs or T3 turns when
  known, Agent-browser session and network windows. Keep unavailable,
  stale and stopped distinct. Show last successful observation. Group
  unrecognized Containers separately with no controls.
- Start a chosen Project with its existing Compose preference. Offer
  separate stack controls. Confirm stop, restart and Stop all against the
  actual targets, showing active work, unavailable checks and exclusions.
  Preserve Compose-aware shutdown and data. A state change during the
  confirmation invalidates it. Show progress and a result per Project.
- Show a count of pending reviews when available and link to the existing review surface.
  Keep review decisions there. When that service is absent, show its status
  without starting it or enabling protected changes.

### Subsequent slices for the PRD

1. **Network and logs.** Separate firewall DNS denials from Agent-browser
   proxy denials. Group by Project, source and hostname with first and last
   occurrence and count. Show the observed domain or URL only at the
   granularity available. Offer allow, revoke and timed access with a
   preview of scope, duration and affected Projects. Keep the two timers
   independent. Follow Compose and Boxa logs with filters, pause, search,
   jump to latest, copy selected redacted lines and clear gap indicators.
2. **Agent Browser.** Start, inspect and stop the isolated Boxa session
   per Project. Show its own allowlist, expiry and session summary. Keep
   T3's built-in browser access a separate setting. The owner favors it
   off on new Lab installs, with an explicit GUI override. Track that
   change separately and preserve existing settings and active sessions.
3. **Updates.** Show installed, available and actually running versions of
   Codex CLI and Claude Code for HOST and Boxa. Identify the installation
   owner and scope first. One Update action per real installation, with
   confirmation of impact, progress, version verification, recovery guidance
   and provider refresh. Defer while affected work runs. Mark old processes
   needing restart. Never interrupt a session silently.
   - Boxa Codex can be shared via `boxa-npm-global`. HOST Codex is separate.
   - Linux and WSL commonly share HOST Claude read-only with Containers.
     Distinguish an image fallback and the macOS shared Linux volume.
     Disable unsupported updates with a reason. Do not promise independent
     per-Project installations when one change affects several Projects.
4. **Review and CLI coverage.** Keep the requested rebase comparison and
   Agree, remove lines and abort workflow above.
   Resolve approval scope and concurrent changes separately before enabling
   any host Git action. Inventory the remaining CLI groups, including ports,
   connections, MCP, Jobs, worktrees, resources, diagnostics and maintenance.
   For each, record read-only, actionable, deferred or CLI-only with a reason.

### Proposed architecture to challenge

Reuse host-side Python operations from `scripts/t3-host-lab/controls.py`,
`stacks.py` and `scripts/t3_updates.py` after separating T3-specific lookups.
The older updater targets Container-hosted T3. Check how Lab refresh and
HOST Codex should work before reusing it. Compare adding pages to
`scripts/review/server.py` with a separate loopback service sharing domain
code. Prefer an independent lifecycle and separate authorization so opening
the dashboard never grants approval rights. Include this trade-off in the PRD.

### Real-time updates

Start with local HTML, CSS and JavaScript modules, no CDN or runtime Node
requirement. Load a snapshot, then one authenticated server-sent event
stream per open dashboard for state changes and selected log lines.
Use typed HTTP POST actions and operation IDs. A single host collector
shares Docker events across tabs, reconciles periodically, and checks other
sources at a bounded rate. Keep a last-known snapshot visibly marked as stale
while disconnected. Disable actions until a fresh read confirms the target. Subscribe to detailed logs only on demand.
Bound queues and retained lines. After reconnect, resume by event ID or
fetch a new snapshot when history is missing. Never replay a command.
Compare WebSockets if an actual bidirectional need emerges.
Measure before adding a framework. If the interface needs complex shared
state, compare a small compiled UI against the cost of a new build step.

References for the transport discussion include [Docker events](https://docs.docker.com/reference/cli/docker/system/events/)
and [server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events).

### Questions to settle with the owner

- Is the first screen useful with start, stop and activity alone, or must
  live denials and a log viewer be part of the first release?
- What should Stop all do with active Jobs, a running turn, unavailable
  activity data, or a Project in the middle of review?
- Which updates can run at once, which must wait, and what should the UI
  do if the installed CLI is managed by an external package manager?
- Which approvals can reuse the review UI, which need a separate owner
  confirmation, and which actions must remain CLI-only?
- Can the dashboard run independently of both T3 and protected changes?
  Compare one service with separate authority against two independent
  services. Decide lifecycle, startup, tray or launcher and notification links.
- Is the first version local to each machine? Keep remote and mobile access
  out of the initial listener until there is an explicit access design.

## Related

- `protected-changes/issues/12-rebase-state.md` (reported, not blocked;
  DANGER notification now has a warning icon and no click action until this
  page exists)
- `protected-changes/issues/13-launcher-wiring.md`
- `docs/protected-git.md`, section "Rebase state: reported, not blocked"
