# 02 — `boxa remove` from the picker asks for the name

Status: done

## Parent

ADR 0006 and issue [01](01-stop-clean-needs-the-name.md), which has the rule and
the helper.

## Why

`boxa remove` without a name opens a picker, and one Enter deletes the volumes of
the chosen Project and its forge and SSH settings. `* Remove all` does that for
every Project. Nobody is asked.

## Spec

1. **`remove NAME` and `remove PATH`:** as today, no question.
2. **`remove` without a name:** after the choice Boxa says what is deleted (the data
   of issue 01 plus the registered path, forge and SSH settings and the ssh-agent)
   and that the files of the Project stay. It goes on only when the person types
   exactly what the picker showed: the name, or the path for an entry that has only
   a path.
3. **`* Remove all`:** Boxa lists the Projects and asks for `remove all`.
4. Anything else, also an empty answer, Ctrl-C and the end of input: "Nothing was
   deleted.", exit 1, no second try.
5. Without a terminal `remove` without a name is an error, exit 1. With nothing to
   remove it still says so and exits 0.
6. The question uses the helper of issue 01.
7. The picker for several paths of one named Project (`* Purge all paths`) stays as
   it is: the name was typed.
8. Help text and ADR 0006 say the rule.

## Acceptance criteria

- [x] Choice and exact name: only that Project is deleted, as `remove NAME` does.
- [x] A wrong name, an empty answer, Ctrl-C, end of input: exit 1, no `volume rm`, `projects.json`, `forge.conf`, `ssh.conf` and the key registry byte for byte unchanged, ssh-agents still running.
- [x] `* Remove all` deletes only after `remove all`; `y`, `yes`, `all` or the name of one Project delete nothing.
- [x] An entry with only a path asks for that path.
- [x] `remove NAME` and `remove PATH` work as before, also without a terminal; `remove` without both is an error there.
- [x] Proven on a real pty. The cases in `tests/remove.sh` that choose `* Remove all` through `BOXA_PICKER_TEST_CHOICE` move to the pty and keep what they proved.

## Blocked by

- [01 — `boxa stop --clean` needs the name](01-stop-clean-needs-the-name.md)

## Comments

2026-12-26 — Implemented, not reviewed yet (one review follows for the whole feature).
`tests/test_remove_pty.py` (14 tests, real pty, numbered picker, stand-in `docker`,
real ssh-agents) proves every criterion: 43 wrong answers for a name, a path and
`* Remove all`, Ctrl-C and end of input included, delete nothing, write none of the
four files and leave the agents running. The new cases fail on `9ddd713`. The
`* Remove all` cases of `tests/remove.sh` moved there, and so did its two cases that
chose one entry without a name, because the picker now needs a terminal. The pty
harness is shared in `tests/boxa_pty_support.py`. Not tried with a real fzf.

An entry with only a path also deletes volumes, routes and HTTPS files kept under the
name of its directory, as `remove PATH` always did, also when another path uses that
name. The question says so when there is such data.
