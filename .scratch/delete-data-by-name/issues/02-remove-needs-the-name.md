# 02 — `boxa remove` from the picker asks for the name

Status: ready-for-agent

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

- [ ] Choice and exact name: only that Project is deleted, as `remove NAME` does.
- [ ] A wrong name, an empty answer, Ctrl-C, end of input: exit 1, no `volume rm`, `projects.json`, `forge.conf`, `ssh.conf` and the key registry byte for byte unchanged, ssh-agents still running.
- [ ] `* Remove all` deletes only after `remove all`; `y`, `yes`, `all` or the name of one Project delete nothing.
- [ ] An entry with only a path asks for that path.
- [ ] `remove NAME` and `remove PATH` work as before, also without a terminal; `remove` without both is an error there.
- [ ] Proven on a real pty. The cases in `tests/remove.sh` that choose `* Remove all` through `BOXA_PICKER_TEST_CHOICE` move to the pty and keep what they proved.

## Blocked by

- [01 — `boxa stop --clean` needs the name](01-stop-clean-needs-the-name.md)

## Comments
