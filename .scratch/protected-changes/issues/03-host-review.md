# 03 — Review a proposed change in a host-only browser

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Deliver a complete review flow for a harmless fixture. An agent submits
a bounded proposal through a Boxa command. Boxa notifies the user and
allows a separate host browser to approve or reject the displayed version
without T3 running.

## Acceptance criteria

- [x] Host-owned policy resolves a Project key, target and allowed scope. Treat request content and attribution as untrusted. No caller-supplied host destination, executable command or arbitrary host file reads. Keep decisions, snapshots and credentials outside all Project and profile mounts.
  Proven by `tests/test_review_policy.py` and `tests/test_review_transport.py` (including an inner `golang:1.22` container writing through the real `boxa-review` and planting a symlink to a host file and a FIFO). The outbox mount into real Containers is not wired.
- [x] Windows and Linux notifications open a local, escaped, colored diff that identifies effect and target. A non-clickable notification has a host-only way to open pending changes. Opening a link never grants approval. Coalesce repeats and keep pending work across restarts.
  Proven in the Container with a recorder and stubbed `powershell.exe` and `notify-send` (`tests/test_review_notify.py`). Proven on the host for WSL2 in NAT mode: a real Windows toast, its click, coalescing, restart and `boxa review open` in host test 03 (`.scratch/tmp/handoffs/host-test-03-result.md`), and the toast and browser launch without Windows directories on PATH in host test 03b (`.scratch/tmp/handoffs/host-test-03b-result.md`). A real `notify-send` click on native Linux has no host evidence.
- [x] Use a separate host-authorized session with safe browser launch and no credentials in logs, notifications or shared files. Test that the agent browser, unauthenticated loopback, T3 cookies and cross-origin requests cannot read sensitive content or decide. Reject stale, replayed and wrong-scope actions.
  The session model and every negative case are proven against a real loopback server (`tests/test_review_session.py`). The agent browser is modelled as a loopback client without the state directory or the cookie jar. Proven on the host: the Windows browser reaches the WSL `127.0.0.1` listener in NAT mode and opens the session (host test 03, `.scratch/tmp/handoffs/host-test-03-result.md`); Approve, Restore and Reject work in Zen 1.27.1b (Firefox 162) and Edge 159 (Chromium) on `95f5b55`, and a POST with `Origin: null`, no Origin or a foreign port returns 403 even with a valid session and token (host test 03b, `.scratch/tmp/handoffs/host-test-03b-result.md`).
- [x] Approve only the displayed base, new bytes, destination and scope. Recheck before applying from host-owned storage. Concurrent edits or changed targets require a new diff. Rejection, crash or no answer leaves the active version intact. Demonstrate recovery without partial activation.
  Proven by `tests/test_review_apply.py`, including a real SIGKILL at each of the four activation steps for approval and for restore.
- [x] Record decisions and restorable non-secret versions for 30 days. Enforce expiry, withhold secret-bearing changes from stored diffs and notifications, and explain when restore is unavailable. Restore requires a fresh conflict check and explicit confirmation.
  Proven by `tests/test_review_history.py` with an injected clock.

## Blocked by

None — can start immediately.

## Comments

Use synthetic targets only until issues 01 and 02 establish what can be enforced. Reuse the notification conventions in ADR 0009 and account for agent-browser loopback access in ADR 0010.

**2026-12-21:** Issue 01 is done. The agent has no general write to repository configuration under L3, so the proposal command is its only path for tracking, remotes and submodule initialization.

**2026-12-21, implementation:** Built the review flow for synthetic `file` targets. Nothing is enabled: no Container mounts an outbox and `boxa review serve` starts only by hand.

- Host core: `scripts/review/` (stdlib only), entry `scripts/review.sh`, dispatched early as `boxa review ...` in `docker-run.sh` (plus one help line). Container command: `scripts/review-submit.sh` (`boxa-review submit|status`). User doc: `docs/review.md`.
- Transport: one outbox per Project at `~/.local/state/boxa/review-inbox/<channel>/`, channel = hash of the Project key. The host takes the Project key from the channel, the destination, effect, scope list and secret flag from `~/.config/boxa/review/policy.json`. Status goes back as `<request-id>.status.json` in the same outbox.
- State: `~/.local/state/boxa/review/` (0700): proposals, content snapshots, apply journal, launch-ticket hashes. The service refuses a state, inbox or policy location that overlaps a policy Project root, a profile directory or another Container mount.
- Session: `boxa review open` mints a single-use secret (2 min, this server instance only) and opens `/r/<instance-root>/auth/<secret>`. The server sets an `HttpOnly; SameSite=Strict` cookie scoped to the random per-instance root path, because browsers share `127.0.0.1` cookies across ports.
- Tests: `PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_review_*.py'` runs 107 tests after the review fixes, all pass. The Docker cases use the local `golang:1.22` image with `--network none` and are skipped without it. `bash tests/help.sh` passes.
- Simulated: notifications and browser launch (recorder, stubbed `powershell.exe`, `notify-send`), the agent browser (a loopback client without the state directory or cookie), the Container (inner `docker run` with the outbox and `scripts/` mounted).
- Needs the host: `.scratch/tmp/handoffs/host-test-03.md`. Real Windows toast and click, whether the Windows browser reaches a WSL `127.0.0.1` listener, the real default-browser launch, a native Linux `notify-send` click.
- Remaining work for the final product: mount `review-inbox/<channel>` at `/run/boxa-review/outbox` in each Project's Container, ship `review/` and `boxa-review` in the image, decide how `boxa review serve` starts, and add real target kinds (issues 04 onwards).
- Design notes for the owner: the Windows toast opens a credential-free URL, so it shows the diff only when the default browser already holds a review session from `boxa review open`; otherwise the page says to run that command. On Linux the click runs `boxa review open <id>` itself. A pending secret-bearing change shows its diff in the authorized session; its snapshots are deleted when it is decided. An approval interrupted by a crash before the rename returns the proposal to pending and needs a new approval.

**2026-12-21, review:** Codex review ran five rounds on one thread, the fifth is clean. Fixed findings: the diff dropped line terminators, so a changed terminator or a removed final newline rendered as no difference while staying approvable; restore did not recheck the current policy; a content line starting with `++` skipped the hidden-character rendering; a non-UTF-8 base could compare equal to a different proposal; invisible combining marks passed through, and a note with a lone surrogate made the proposal page fail. The diff now shows only printable ASCII and tab unmarked, lists every other letter, digit and symbol by code point after the line and spells out everything else in place.

**Status after review:** criteria 1, 4 and 5 are proven. Criteria 2 and 3 are proven in the Container against a recorder and a real loopback server, and stay unticked until the host runs `.scratch/tmp/handoffs/host-test-03.md` (real toast and click, default-browser launch, Windows browser reaching a WSL loopback listener). The issue stays `in-progress` until then.

**2026-12-21, host test 03:** The host ran `host-test-03.md` on commit `dd9d9de` (WSL2 in NAT mode, Zen 1.27.1b on Firefox 162). Result in the untracked `.scratch/tmp/handoffs/host-test-03-result.md`.

- PASS on the host: the Windows browser reaches the WSL `127.0.0.1` listener in NAT mode, the toast and its text, coalescing, a click with and without a session, `boxa review open`, the diff page and its headers, hidden-character markers, restart, and nothing written outside the temporary tree.
- **Blocking FAIL:** every form POST (Approve, Reject, Restore) returned 403 "Cross-origin request refused". The server sent `Referrer-Policy: no-referrer` as a header and as a meta tag. A browser then sends `Origin: null` with a form POST, and the Origin check refuses it. The failure was safe: no target changed. With `same-origin` in both places, in the host's private copy, steps 4 to 9 passed.
- Fix: both places now say `same-origin`. The Origin check is unchanged and still refuses `Origin: null`.
- **Why the tests missed it:** they set the Origin header by hand. A unit test with a hand-set Origin cannot cover what a browser derives from a response. `rs.Browser` now remembers the referrer policy of the page it loaded and sends `Origin: null` for a `no-referrer` page, and `BrowserOrigin` in `tests/test_review_session.py` checks that no response declares such a policy and that Approve, Restore and Reject work from loaded pages. Without the fix 20 tests fail. This models one browser rule. It does not replace a real browser, so the host repeats Approve, Reject and Restore (`host-test-03b.md`).

Decisions on the other host findings:

- **Finding 2, PATH without Windows tools (decided, fixed in part).** A T3 or service environment has no `powershell.exe` on PATH, so the toast and the browser launch were skipped silently. `platform.py` now falls back to the fixed System32 location under `/mnt/c`, and an undelivered notification writes a log line that points to `boxa review list`. `boxa review open` already reported a failed launch. Open: a WSL installation with a different automount root, and how `boxa review serve` starts at all. Both belong to the decision on starting the service.
- **Finding 3, the agent's note (decided, fixed).** The note is free text from the agent and could hold a secret. The store now keeps it only while the proposal is pending and drops it at any decision, including a superseded proposal. A classifier for notes was rejected: the note is not needed after the decision, so removing it is simpler and has no false negatives. While pending, the note still sits in the 0700 state directory and shows in the authorized session only.
- **Finding 4, T3 cookies reach the review server.** Expected: browsers share `127.0.0.1` cookies across ports. The review server ignores and never logs them. The reverse direction is covered by the cookie path. No change here; it concerns T3 more than review.

Criteria 2 and 3 stay unticked and the issue stays `in-progress` until the host confirms Approve, Reject and Restore on the fixed commit in a real browser.

**2026-12-21, host test 03b, done:** The host ran `host-test-03b.md` on commit `95f5b55` (WSL2 in NAT mode). Result in the untracked `.scratch/tmp/handoffs/host-test-03b-result.md`. Every step passed.

- Approve, Restore and Reject work in Zen 1.27.1b (Firefox 162, the default browser) and in Edge 159 (Chromium). Both send `Origin: http://127.0.0.1:<port>` and `Sec-Fetch-Site: same-origin`.
- With a valid session and token, `Origin: null`, a missing Origin and a foreign port each return 403. The target stays unchanged.
- The agent's note is gone from the state, the inbox and the blobs after a decision.
- The toast and `boxa review open` work with no Windows directory on PATH, through the PowerShell fallback path.
- New limit, documented in `docs/review.md`: when the default browser is not running yet, the consumed `/auth/` link stays in the command line of the browser process, readable by Windows processes of the same user. The ticket is single-use and lasts two minutes, so the risk is low.

Criteria 2 and 3 are ticked on the evidence of host tests 03 and 03b. Still without host evidence: WSL mirrored mode, native Linux with `notify-send`, macOS, a real Container with a mounted outbox, and `boxa review serve` started as a service or under T3.
