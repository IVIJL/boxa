# 23 — A click on a proposal's notification opens the proposal

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## Why

Host test 19, 2026-12-27, WSL2: the owner clicked the notification of a waiting
proposal and got "This browser has no review session", with
`boxa review open` as the way on. The page opened only after that command. This is
documented, issue [18](18-rebase-approval.md) says "The link of a proposal still
needs a session", but the owner had ruled out on 2026-12-25 that the default way
sends them to a terminal. The notifications of waiting Git commands and of rebase
states already carry a launch link that starts a session once.

**Owner decision, 2026-12-27:** the notification of a proposal gets a one-time link
like those of a waiting Git command and of DANGER. This replaces the sentence in
issue 18. The terminal way stays.

## What to build

The link in a proposal's notification starts a session once and opens the page of
that proposal. The summary for three or more proposals does the same for the list.

## Acceptance criteria

- [ ] A click on the notification of a proposal opens its page without a terminal step, also in a browser without a review session. A click on the summary opens the list the same way.
- [ ] The link works once. Its secret is stored only as a hash, belongs to the running server, and is in no log. It opens a page and decides nothing: Approve and Reject still need the session, the anti-forgery token and the displayed digest.
- [ ] The link ends when its proposal is approved, rejected, replaced or stale, also when the decision was made in a terminal, and when the server ends. The link of a summary ends when none of its proposals waits. A used or ended link says which it is and leads to what waits now, as for a Git command.
- [ ] When the link was used, no browser session is left and the proposal still waits, a new notification brings a new link. It replaces the old one without a new alert, as for a rebase state.
- [ ] A notification that could not be delivered leaves no valid link behind.
- [ ] The text of the notification stays: `boxa review show` or `boxa review list` first, no content, no agent's note, no credential in the text. `boxa review open` and the terminal commands work as before.
- [ ] Linux: a click still asks for the server that runs then. macOS with `terminal-notifier` gets the launch link.
- [ ] `docs/review.md` describes one behaviour for all three kinds of notification, with the exposure of a link that lives as long as the proposal waits. The text about a click without a session goes. The comments in the code that say the same are updated.
- [ ] Tests over HTTP with a real server cover each point and fail without the change. The review suite passes.
- [ ] Host run on WSL2: a click on a real toast opens the proposal in a browser without a session, and again after the session is gone.

## Not in this issue

- Extending the life of a session or keeping it over a restart of the server.
- A notification without a click for proposals after the server ends. They go away then, and the next server announces what still waits.

## Blocked by

None — can start immediately.

## Comments

**2026-12-27, triage:** From finding 1 of host test 19. The owner decided on the one-time link. Chosen here and not discussed: the summary gets one too, and the new notification after a used link comes without an alert. A proposal can wait for days, so an alert each time a session ends would be noise.
