# 01 — `boxa stop --clean` deletes data only for a Project named in full

Status: done

## Parent

ADR 0006 (picker conventions). Related: host-test-findings
[02](../../host-test-findings/issues/02-stop-unknown-name.md) and
[14](../../host-test-findings/issues/14-stop-all-last.md), whose
behaviour stays for `stop` without `--clean`.

## Why

2026-12-26: the owner ran `boxa stop --clean playground`. There was no such
Container, so the picker opened with `boxa-boxa` preselected. Enter would have
deleted the data of the Boxa they were working in. In the same picker
`* Stop all` deletes the data of every Boxa, although `boxa stop --all --clean` is
refused on purpose.

Rule agreed with the owner: **data is deleted only when a person typed the exact
name of the Project.** Stopping stays easy.

## Spec

1. **`stop --clean NAME`, the Container exists:** as today, no question. The name
   was typed, scripts keep working.
2. **`stop --clean NAME`, no such Container:** an error, exit 1, with and without a
   terminal. No picker. Nothing is stopped or deleted. The text names the missing
   Container, lists the existing ones, and gives the hint for a Project without a
   Container: `boxa remove NAME`, which deletes also its forge and SSH settings.
   The hint without a terminal says the same.
3. **`stop --clean` without a name:** the picker without `* Stop all`. After the
   choice, and before anything is stopped, Boxa says which data is deleted and
   that the files of the Project stay, and asks for the name of the Project. Only
   the exact name goes on. Anything else, also an empty answer, Ctrl-C and the end
   of input: "Nothing was stopped or deleted.", exit 1, no second try.
4. Without a terminal `stop --clean` without a name is an error, exit 1.
5. The question is one helper in `lib/picker.sh`, because issue 02 needs it too. It
   reads from the terminal. There is no environment variable or flag that answers
   it, also not for tests.
6. `stop`, `stop NAME`, `stop --all` and `stop --clean --all` do not change.
7. The branch of `* Stop all` that deletes data goes away with its last caller.
8. Help text, completions (if they describe it) and ADR 0006 say the rule.

Data that `--clean` deletes: shell history, the inner Docker with its images and
volumes (databases in them too), the gh and glab logins, Jobs, the T3 data of the
Project, routes and HTTPS files. Check the list against
`BOXA_PROJECT_VOLUME_SUFFIXES` in `lib/naming.sh`.

## Acceptance criteria

- [x] `stop --clean nosuch`: exit 1, no picker, no `docker stop`, `rm` or `volume rm`, with and without a terminal; the list of Containers and the hint are there.
- [x] `stop --clean alpha` deletes only the data of alpha without a question, also without a terminal.
- [x] `stop --clean`, choice and exact name: only that Container is stopped and only its data deleted.
- [x] `stop --clean`, choice and a wrong name, another existing name, an empty answer, Ctrl-C or end of input: exit 1, nothing stopped, nothing deleted.
- [x] The picker of `stop --clean` has no `* Stop all`; the picker of `stop` still has it and deletes no data.
- [x] The question appears before the first `docker stop`.
- [x] Proven on a real pty (`tests/test_stop_name_pty.py`), with the numbered picker; the old expectations there and in `tests/stop-all.sh` (`stop --clean` with choice `a`) are replaced, not only removed: what they proved about routes, HTTPS files, the T3 volume and a failed `docker stop` stays covered for one Container.

## Blocked by

None.

## Comments

2026-12-26 — Spec agreed with the owner in chat ("to zní jako plán"). The owner had
first said that stopping on a wrong name would be fine; the stricter version,
nothing at all happens, was proposed and accepted.

2026-12-26 — Implemented, not reviewed yet (one review follows for the whole feature).
The question is `picker::confirm` in `lib/picker.sh`. `tests/test_stop_name_pty.py`
(23 tests, real pty, numbered picker, stand-in `docker`) proves every criterion: 14
wrong answers, Ctrl-C and end of input included, stop and delete nothing, and
`BOXA_PICKER_TEST_CHOICE` does not answer the question. `tests/stop-all.sh` keeps the
proof about routes, HTTPS files, the T3 volume and a failed `docker stop` for one
named Container. The new cases fail on `13c7836`. Not tried with a real fzf.

2026-12-26 — Codex review of the whole feature (`13c7836..d29c66e`): round 1 found
that a Ctrl-C right after the question could wait for the next Enter, fixed in
`d29c66e` with a test that fails on the old code; round 2 clean. Not tried with a
real `fzf`, which is not in the Container.
