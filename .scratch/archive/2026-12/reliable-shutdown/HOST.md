# Host check of the reviewed candidate (issue 05)

2026-12-29 · Run on WSL2, see [the host evidence](host-check-aeddf9c.md) · [Issue 05](issues/05-host-release-check.md) · [Offline result](RESULT.md) · [Plan](PLAN.md)

This is a plan, not a command to run. Every step needs the owner's approval in the host
session. A pass here is no permission to push, update, install or restart anything.

## Candidate

- Code: `aeddf9c0d7146aacecf585d3f5cda1561943d728`. Later commits on `main` change only
  `.scratch/`. Check with `git diff --stat aeddf9c HEAD -- . ':!.scratch'`, it must be empty.
- The installed clone stays on `3c4e46d`. Do not replace it, the image, the CLI or the live
  Lab. Run the candidate from a temporary `git archive` of the SHA, as in
  [H5 on 8843f5f](../memory-pressure-livelock/host-checks-8843f5f.md):
  temporary HOME and configuration, a Docker wrapper that lets through only the fixtures,
  private substitutes for the shared volumes, a separate network.

## Before anything runs

- Free checks first, without Docker: `git status`, the SHA, and `shellcheck -x docker-run.sh`
  if wanted (about 70 s, clean in the Box).
- Memory PSI near zero and several GiB free. Stop adding work when it rises.
- Fixtures: two or three fresh Projects with unique names (for example `rs05-<random>-a`),
  each with a sentinel file in a persistent volume, a small Compose service with a known
  `stop_grace_period`, and a test ownership label. Record the name, the full ID and
  `StartedAt` of each before every step, and compare them after it.
- The Lab: a second Lab instance on its own port and state directory, with a catalog that
  holds only the fixtures. Never the owner's Lab, never a real `stop --all` or Quit.
- Delays are made with a sleeping process or a wrapper around `docker exec`. No memory
  pressure, no frozen engine, no stopped daemon.
- One independent way to end each fixture (`docker stop <full ID>` by the operator).

## Checks and what to expect

| Check | Expected |
| --- | --- |
| A. Healthy stop | `boxa stop <fixture>` typed at the prompt ends as on `3c4e46d`: no new prompt, no countdown, about the same time. The Compose service gets its grace. Sentinel intact after a new start. |
| B. No password | With no cached sudo ticket (`sudo -k` in the test shell only), `boxa stop` of a fixture and `boxa remove` of a fixture never ask. With an Agent-browser session of the fixture, if one can be made in isolation: the stop ends, names what is left by kind and prints `Finish it: boxa agent-browser stop <project>`. Else say that this stays on doubles. |
| C. Early recovery | Delay the inner cleanup past its limit. The window names the reason and counts down from 120 s. Let the delay end, press `r`: the ordinary stop goes on, the cleanup does not run twice, one outer stop. |
| D. Cancel | Same delay, press `c` and in a second run Ctrl+C: nothing more is sent, the message says what was already sent, the Container runs with the same ID and start, the terminal is usable. |
| E. Expiry | Same delay, no input. After 120 s one `docker stop -t 10` by the full ID, no exec, kill or removal after it. The Container stays as exited with the same ID, all volumes and the sentinel stay, Traefik and DNS of the test stay. A plain start brings it back. |
| F. Not eligible | The same stall from a script, a pipe and with `--clean`: no window, the old unknown result and rerun advice. |
| G. Bulk with a foreign name | A lookalike Container `boxa-rs05_x` without the marks of a Boxa next to a fixture, through the wrapper's limited inventory: the fixture is stopped, the lookalike is untouched and named as left alone, the result is nonzero. |
| H. Lab panel | In the isolated Lab: a stalled Stop shows the stage, the reason, the next step, the risk and the seconds in Czech with „Znovu ověřit", „Zastavit nouzově teď" and „Zrušit vypnutí". Two tabs show one countdown, a reload and a reconnect do not reset it, a click in the second tab after a decision does nothing. Cancel leaves the Lab open and names what was sent. The reply to the cancel itself already has `recovery=null` and no clock or emergency choices, and it can still say `done=false` with the row `working`, the server does not wait for the result. The first progress after it has `done=true`, `ok=false`, the row `cancelled`, `sent=false` and „Skrýt". Assert the two separately. |
| H7. Two operations on one Project | Hold the last write of the worker of a cancelled stop A (`Record.row(name, owner, window=None)`), let A finish, confirm a new stop B of the same Container. Release the held write while B waits in its window: B keeps its window ID, the running countdown, the risk and all three choices, also after a reload. A choice with the numbers of A gets HTTP 409, the ones of B are taken. Cancel B: nothing is sent, same ID and start. |
| I. Isolated Quit | Quit of the isolated Lab with one stalled and one healthy fixture: the healthy one stops at once, the stalled one ends at expiry, then Lab, keep-awake and the window close in that order, only with every end confirmed. With an unknown outcome the Lab stays open. |
| J. Partial cleanup in the panel | If B made a leftover of files only (`files`, `files-unknown`): a warning on the row of the Project, for up to 600 s after the action is done, gone after a restart of the Lab (ADR 0035). A possible open access (`processes`, `display-grant`, `firewall-rule`, `unknown`) is a notice of its own that stays, also after a restart of the isolated Lab, until „Beru na vědomí" (ADR 0039). |

For every check keep: the call trace of the wrapper, exit status, times, ID and `StartedAt`
before and after, the state of the volumes and the sentinel.

## Stop conditions

An identity mismatch, a call of the wrapper outside the fixtures, rising memory pressure,
an engine that stops answering, or anything that touches a real Project, the live Lab,
Traefik or DNS of the owner: stop, change nothing more, report.

## Cleanup

Remove only what the session made: the fixture Containers and their volumes by full ID and
label, the test network, the private substitutes, the temporary tree, HOME, configuration
and CA, the isolated Lab state. Then show that no object with the test label or prefix is
left and that the owner's Boxas, Traefik and DNS have the same IDs and start times as
before.

## Record

Write the outcome to `.scratch/archive/2026-12/reliable-shutdown/host-check-<short SHA>.md`: SHA,
environment, each check with pass, fail or not run, what stayed on doubles, the cleanup,
residual risks, the platform scope. The release decision is separate and belongs to the
owner.
