# RC1 of the T3 Lab web client: rules for every issue of the batch

Goal: the owner can move from the compiled Lab to a client built from the
source of T3 0.1.18, with every function kept and sending at least as fast.
Batch: issues 13 to 18, one after the other. Base commit `75b39a1`.
Issues 03 to 09 are on hold and not part of it.

## Code

- Maintained code goes to `scripts/t3-client/`: Boxa's TypeScript modules, an
  ordered patch series for 0.1.18, build, package and browser tests. No upstream
  tree, no binary, no archive in Git. `proof/` of issues 10 to 12 stays as it is.
- `scripts/t3-host-lab/` is the compiled Lab and the way back. Do not fix or
  change its client (`web_hooks.py`, `wake.js`, `boxa-lab.js`). Its host parts
  (`picker.py`, `wake.py`, `bridge.js`, `launch.py`, `ready.cjs`) serve both clients.
  Change them only when an issue needs it, without a change for the compiled client.
- Patches to T3 stay narrow: a few lines at an integration point, the logic in
  Boxa's module. A module stores no user choice of its own.
- Texts for the user are Czech, as in the compiled Lab. Code and comments are English.

## Behavior that must hold in every issue

- HOST at most Auto, by default what the Lab preferences say. Full Access only
  for a verified Boxa provider in its own Project. No mode goes up without the
  user. The mode on screen is the mode the CLI gets.
- Project, thread, provider and target are never mixed up. No fallback to HOST.
- Opening, reading and typing never start a Boxa, never send text anywhere and
  never ask a model.
- A refused message stays in the draft with its pictures. A delivered one does not.
- No change to server permissions, MCP, logins, history or keep-awake.

## Isolation and memory

- Everything heavy runs in disposable Inner containers of this Boxa with
  synthetic data and the stand-ins of issue 12. Never the live Lab, its data in
  `~/.local/state/boxa/t3-host-lab`, host accounts, or containers of others.
- One heavy step at a time under the guard and lock of
  [issue 12](proof/client-delivery/guard.sh):
  two CPUs, a timeout, the whole Boxa watched, own step killed over 8 GiB or when
  the usage cannot be read. Never raise the limit and never retry unchanged.
- Check for surviving processes of your own before the next step. Remove your own
  containers and results at the end. Inputs worth keeping between issues, such as the
  official archive and pnpm's downloads, go to `/tmp/t3-client-cache`. The last issue removes it.
- No push, no publishing, no CI run, no restart of the Lab or a Boxa.

## Closing an issue

The owner shortened the tests on 2026-12-28. This rule wins over a longer proof in an issue.

- While coding: types, lint and the module tests of the changed module, 3 minutes at most.
- Closing an issue: one build and one browser step for the new function, with one start of
  server and browser, 10 minutes at most together. It includes one send whose mode on screen
  equals the mode at the CLI. A passed test is not repeated.
- The complete browser run, shortened to about 15 minutes, happens once at the end in issue 18.
  Its findings are fixed there, and only the failed step runs again.
- No more speed measurement and no comparison with the compiled client, except the switch to
  the new client and back. Steps wait for a state, not for a fixed time.
- Two failed tries at the same thing: record it as an open point with a check for the host and
  go on. A send in a higher mode, to a wrong target, lost or doubled is a blocker instead.

Hard checks with a non-zero exit, no `SEE` or `OBSERVED` lines standing in for one.
Tick only what a test proved. Say what was simulated and what is left for the host.
Raw logs go to `.scratch/tmp/`, a short result into the issue. One local commit.
