# 06 — Refuse a confirmation from an outdated T3 panel

Status: done

Type: AFK

## Parent

[Batch and decision table](../PLAN.md) · [Lab](../../../../../docs/adr/0039-t3-host-lab.md) · [Shutdown](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [04](04-lab-recovery.md) · [finding in 05](05-host-release-check.md)

## Problem

The picker accepts a page that was loaded before an update of the Lab, as long
as it has the owner's T3 session. Such a page sends the same `/control` and
`/quit` bodies as before. Its dialog shows neither the text about the emergency
end, nor the countdown, nor the state of Boxa Jobs. The server takes its
confirmation as consent to all of that: a stuck stop ends by force after the
window, an unknown Job state is passed as confirmed, and a restart ends a Job
that the dialog never showed. Decided by the owner on 2026-12-29: fix before
release.

## What to build

A version check of the confirmation dialog. The page states which dialog it
drew and what that dialog showed, and the server refuses a confirmation that
does not state it.

- The page has its own constant for the version of its confirmation dialog. It
  is not copied from a response of the server. The server has the same constant.
  A test fails when the two differ.
- A confirmation of `stop`, `stopAll`, `restart` and Quit carries that version.
  A confirmation of `stop`, `stopAll` and Quit carries also the seconds of the
  emergency window that the dialog showed. The page sends them only from the
  code that drew that text, from the preview it drew.
- The server refuses a confirmation of these four actions that has no version,
  another version, no seconds where the preview had them, other seconds than
  the preview of that operation had, or seconds for a restart. The refusal is
  one Czech sentence that asks to reload the page and says that nothing was
  stopped. It happens before any stop, any recovery window, any record of an
  operation and any change of a Container. The old page must be able to show
  it: check how the page of `3c4e46d` shows an error of a confirmation.
- The seconds of the window belong to what the confirmation token signs, so a
  token for one window does not fit another.
- A restart has no emergency mode, as today.
- Everything that is checked today stays and stays at least as strict: origin,
  session and owner, the signed token, its single use and expiry, the exact
  starts and IDs, activity, Job state, the catalog and the record id. The new
  check is one more condition. It is not a proof of a person: a process of the
  same user can send the fields. It ties consent to a page that has the text.
- `stackStop`, `start`, `up`, the terminal actions and the preview requests
  keep their bodies and behaviour.
- No new switch, environment variable or setting that lets the check be skipped.

## Acceptance criteria

- [x] A confirmation without the dialog version is refused for `stop`,
  `stopAll`, `restart` and Quit with the Czech reload text. No CLI run, no
  stop, no window, no operation in the record, the Containers unchanged.
- [x] The same for another version, for missing or other seconds of the window
  on `stop`, `stopAll` and Quit, and for seconds on a restart.
- [x] A confirmation with the right version and seconds works as today for all
  four actions, including the recovery window of a stuck stop and a restart
  without one. Every existing check of token, expiry, replay, identity,
  activity and Jobs still refuses what it refused.
- [x] The page sends the version and the seconds only after it drew the dialog
  with that text, and sends no seconds for a restart. The constants of page and
  server are equal.
- [x] `docs/t3.md` and ADR 0039 say what an outdated page gets now, as an
  amendment that names what it supersedes.

## Comments

Implemented 2026-12-29 on `2b0d27a`, not committed by the agent. All proof is offline.

| Label | Suites | Result | Source |
| --- | --- | --- | --- |
| `06-first` | `test_controls` 31, `test_exit_lab` 21, the page of `3c4e46d` with the refusal of today | pass, 1.9 s; `test_picker.cjs` failed on a name clash in the test itself, fixed | `2b0d27a+4eb2dfd249c8` |
| `06-final` | `test_stopping` 46, `test_picker.cjs`, `test_controls` 31, `test_exit_lab` 21, `test_lab` 26, 8 broken variants of the code | all pass, each variant is caught, 6.4 s | `2b0d27a+dfcdc2a66b09` |

**Criteria.** 1 and 2: `test_an_outdated_page_is_refused_before_anything_happens` in
`test_controls` and `test_exit_lab`, `test_the_old_page_gets_a_message_that_it_can_show`
(real HTTP, 409 with the text for all four). 3: `test_a_token_for_one_window_does_not_fit_another`,
`test_malformed_fields_of_the_dialog_are_no_confirmation` and all tests from before, which
now confirm with the fields, also those of the recovery window. 4: `test_picker.cjs`, which
reads the number of the server from `controls.py`. 5: the documents.

**Decisions.**

- The refusal does not use up the preview, for the quit as well. An outdated tab cannot void
  the confirmation of another one, and the token stays good for one use until it expires.
- The preview of a quit without a running Boxa has no `fallback` any more. Its dialog never
  showed the countdown, so the page must not send seconds for it.
- The page of `3c4e46d` shows the refusal in the notice line of the panel for all four
  actions. It stays there after the refresh, the buttons work again, and T3 gets
  `quit-cancelled` after a quit.

**Orchestrator, after the agent.** The refusal reads "Tato stránka je starší než T3 Lab.
Načti ji znovu a akci zopakuj. Nic se nezastavilo." The tests use the constant. The five Lab
suites ran once more on that text: `final-lab`, `2b0d27a+40eba59c498c`, all pass, 3.8 s.

**Remaining risks.**

- Not verified: a real browser and a running Lab.
- Nothing notices a change of the text without a new number in both files.
- `picker.js` is read from disk for each request, the Python only at the start. Until the Lab
  is restarted after an update, a new page gets "Projekt není dostupný. Obnov seznam." for
  its confirmation from the server of before. After a later raise of the number it would get
  the text about an old page, although the server is the old one. Nothing is stopped then.
- The check is no proof of a person, see ADR 0039.

### Review (2026-12-29)

One Codex review of both commits `2b0d27a..6869d7e` (`gpt-6.1-sol`, high, read only, Job
`20261229T211918-83aixh`, thread `01a2c3ac-053e-7a42-8312-42e8212dc692`): "No discrete
correctness issues were identified". Committed as `dcda63e`. Not checked on a host. Nothing is
pushed or deployed.

### Host check K1 (2026-12-29)

[WSL2 result](../host-check-aeddf9c.md#k1-and-k2-on-6869d7e) on `6869d7e`. All 15 stale or mismatched confirmations across Stop, Stop all, Restart and Quit returned 409 with the expected message before any Docker call or change of operation. On all four previews the same token with the current fields reached the real CLI. The delayed probe allowed cancellation of three operations. Restart failed closed without a recovery window. HTTP only, no old desktop tab.
