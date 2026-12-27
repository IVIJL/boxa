# 23 — A click on a proposal's notification opens the proposal

Status: done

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

- [x] A click on the notification of a proposal opens its page without a terminal step, also in a browser without a review session. A click on the summary opens the list the same way.
- [x] The link works once. Its secret is stored only as a hash, belongs to the running server, and is in no log. It opens a page and decides nothing: Approve and Reject still need the session, the anti-forgery token and the displayed digest.
- [x] The link ends when its proposal is approved, rejected, replaced or stale, also when the decision was made in a terminal, and when the server ends. The link of a summary ends when none of its proposals waits. A used or ended link says which it is and leads to what waits now, as for a Git command.
- [x] When the link was used, no browser session is left and the proposal still waits, a new notification brings a new link. It replaces the old one without a new alert, as for a rebase state.
- [x] A notification that could not be delivered leaves no valid link behind.
- [x] The text of the notification stays: `boxa review show` or `boxa review list` first, no content, no agent's note, no credential in the text. `boxa review open` and the terminal commands work as before.
- [x] Linux: a click still asks for the server that runs then. macOS with `terminal-notifier` gets the launch link.
- [x] `docs/review.md` describes one behaviour for all three kinds of notification, with the exposure of a link that lives as long as the proposal waits. The text about a click without a session goes. The comments in the code that say the same are updated.
- [x] Tests over HTTP with a real server cover each point and fail without the change. The review suite passes.
- [x] Host run on WSL2: a click on a real toast opens the proposal in a browser without a session, and again after the session is gone.

## Not in this issue

- Extending the life of a session or keeping it over a restart of the server.
- A notification without a click for proposals after the server ends. They go away then, and the next server announces what still waits.

## Blocked by

None — can start immediately.

## Comments

**2026-12-27, triage:** From finding 1 of host test 19. The owner decided on the one-time link. Chosen here and not discussed: the summary gets one too, and the new notification after a used link comes without an alert. A proposal can wait for days, so an alert each time a session ends would be noise.

**2026-12-27, implemented:** Only the host run is open.

- **What was built.** `service.py`: `notify` sends a launch link for the page of the proposal or, in a summary, for the list. It remembers which notification names which proposal and the hash of its link. At each look, about once a second, it ends the links of proposals that do not wait any more. So a decision in a terminal needs no message to the server. Until that look the link only opens a page without a decision. A used link without a session is replaced quietly. The files of the Git guard are unchanged, so this change needs no new installation of it.
- **The record.** `notified_instance` is gone from new records. The server's memory answers that question now, as for waiting Git commands. So the server saves no record to announce it, and it does not hold the store's lock while it looks or sends.
- **A failed notification.** The old rule never tried it again on the same server, so a proposal stayed without a notification although a backend worked again. Now it follows `danger.py`: the link ends at once, the next try comes after a minute, and the log has one line for a proposal, not one each minute.
- **A race found by the tests.** Between the end of a link and the start of its session the server could look, see a used link and no session, and send a second link. It happened in 3 of 24 runs with a look every 0.05 seconds. `server.py` now makes that look wait for the session. All three kinds of notification had this fault, and the fix covers all three.
- **Used or ended.** The store now keeps these two apart (`.used` and `.ended`), because the link of a summary leads to the list and nothing else could tell. The link of a DANGER summary profits too.
- **Chosen where the spec is silent.** A newer summary replaces an older one, because Windows shows only one of them. It counts what still waits from both, and the older link ends. When fewer than three proposals of a used summary still wait, each gets its own quiet notification. After a restart of the server the new notification still comes with an alert, as before.
- **Proof.** 16 new tests in `test_review_notify.py`, over HTTP with a real server, and stronger tests there and in `test_review_terminal.py`. The new behaviour tests fail on the code before the change. With 17 single faults put into the new code, each one made at least one test fail. The review suite and `tests/help.sh` pass.
- **Not proven.** A real Windows toast, a real `terminal-notifier`, and a real desktop on Linux. `terminal-notifier` ignores the wish for no alert, as for a rebase state.
- **Seen and left alone.** When the notification of a waiting Git command cannot be delivered, its link stays valid and it is not tried again. `docs/review.md` says that the rule about failures is for proposals and rebase states.

**2026-12-27, final review** (Codex, `ab931ce..e01fa0c`, both issues of the batch): clean in round 1, "No discrete correctness issues were identified". Open: the host run, written down as `host-test-23.md` in `.scratch/tmp/handoffs/`.

**2026-12-27, host run** (WSL2, `e01fa0c`): passed. Both clicks on a real toast opened the page of the proposal without a session, the second one after the session had ended. A decision in the terminal removed the toast from Windows within 2 seconds, and no link was in the log. The owner on the quiet second notification: one does not notice it. It works as specified here.

**2026-12-27, owner's decision after the host run.** The notification that replaces a used link pops up. "Without a new alert" in the criteria above no longer holds. This covers a proposal, the summary of proposals, a rebase state and the summary of those; a waiting Git command popped up already. Only a click makes a new link due, so nothing repeats by itself. Quiet as before: the replacement after a restart of the server, the one after a launcher without a server, and the farewell of a server that ends. Not proven: the second popup on a real Windows desktop, the host run saw only the quiet one.
Commit `dd8f796`; 602 review tests in the Container; Codex review clean in round 1.
