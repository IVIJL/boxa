# 18 — Install RC1 by choice, return to today's Lab, protocol for the host

Status: in-progress

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 12](12-build-and-deliver-web-client.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

The owner gets one local package and can switch the stopped Lab to it and back.

- Bring the installer of issue 12 to `scripts/t3-client/` for use on the host. The
  trust record is in the repository, the package comes from a local path.
  Preferences are not part of the installed client, the launcher hands them over at
  start. Changing one installs nothing and does not use up the way back.
- The usual `boxa t3 --lab`, the shortcut, `--stop-lab`, `boxa update`, `boxa doctor`
  and `boxa t3 install --lab` work with either client. Without a choice of the new
  client nothing changes for anybody. A refresh of the compiled client does not
  end the choice, and a damaged new client gives a clear error, never plain T3.
- The compiled Lab stays installed as a fixed way back.
- Build RC1 twice, compare, run the whole browser run on it, and write
  `HOST-rc1.md` in this feature: install, checks, return, what was simulated,
  what prevents the switch.

## Acceptance criteria

- [ ] Install, repeated install, switch and return work through the commands the owner will type, with the unmodified data directory. No compiler or package manager needed.
- [ ] The switch refuses a running Lab. Interrupted or damaged install leaves the previous choice working.
- [ ] A changed preference reaches the new client at the next start without an install. The way back stays.
- [ ] Without the choice, the present Lab tests pass and its files are the same byte for byte.
- [ ] Two clean builds of RC1 are identical. The complete browser run passes on that package started by the product's launcher, not by a test replacement.
- [ ] The host protocol covers WSL: real Boxas, wake and speed, Windows Chrome, WezTerm, logins, long history and the return, each with an expected result.
- [ ] Own containers and intermediate results are gone. One package with manifest and digest remains outside Git.

## Blocked by

[Issue 17](17-terminal.md)

## Comments

From issue 16: the Lab's real start must write `look` into the `boxa-lab` meta tag.
So far only `scripts/t3-client/e2e/start.py` does. The browser step `panel` in
`e2e/steps.sh` was simplified and has not run since.
From issue 15: its host checks belong into `HOST-rc1.md`.
From issue 17: the browser step `terminal` misses a thread changed while waiting and the
drawer in a running Boxa. Its host checks belong into `HOST-rc1.md` too.
