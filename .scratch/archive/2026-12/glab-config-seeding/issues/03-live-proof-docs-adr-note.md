# 03 — Live proof, docs and ADR 0032 amendment

Status: done

## Parent

ADR 0032 decision 4.

## What to build

Prove the seeded/reconciled config in a real Container and document the
behaviour. The proof project is `playground` only; do not run
`boxa stop --clean` against any other project, because `--clean` deletes the
project's history, docker, gh and glab volumes. Confirm the target project
name before running the command.

Document in the forge docs what the entrypoint does to the glab config on
each start, that a config token under the Forge host is dropped while the
gate delivers `GITLAB_TOKEN`, and that in-box logins to other hosts are kept.
Add a short amendment note to ADR 0032 decision 4 recording the
reconciliation rule so "in-box `glab auth login` is supported" reads
correctly alongside "env wins".

## Acceptance criteria

- [x] On the host: `boxa stop --clean playground && boxa` (playground only),
      then inside the Container `glab auth status` prints exactly one host
      section for the Forge host with no `x` line, and `glab api user`
      returns the agent persona. Record the redacted output in this issue.
- [x] Inside an existing Container whose volume still has the `gitlab.com`
      stub, a plain `boxa stop <project> && boxa` (no `--clean`) leaves
      `glab auth status` clean after restart.
- [x] `docs/forge.md` describes seeding and reconciliation and the token
      precedence consequence.
- [x] ADR 0032 carries an amendment note referencing this feature.
- [x] No image rebuild inside a Container (build runs on the host only).

## Blocked by

- [02 — Reconcile an existing glab config](02-reconcile-existing-glab-config.md)

## Comments

- 2026-09-03: Part A (docs) landed in this commit: `docs/forge.md` now
  describes seeding/reconciliation and the token precedence consequence,
  and ADR 0032 got a dated amendment note under decision 4. Part B (live
  proof) is deferred to the user on the host, since it cannot be done from
  inside this container: run `boxa stop --clean playground && boxa`
  (playground only, never `--clean` on another project), then inside the
  Container check `glab auth status` and `glab api user`; separately, on an
  existing Container whose volume still carries the `gitlab.com` stub, run
  a plain `boxa stop <project> && boxa` (no `--clean`) and confirm
  `glab auth status` is clean after restart. Record the redacted output
  under these two acceptance criteria in this file, tick them, and flip
  Status to done once both are proven.
- 2026-09-07: Live proof failed on two hosts: the seeded config still carried
  the `gitlab.com` stub. Root cause: `boxa-entrypoint.sh` re-execs via
  `setpriv` which keeps `HOME=/root`, so `ensure-glab-config` tried
  `/root/.config/glab-cli`, hit `Permission denied` and the entrypoint only
  logged the warning. Fix: the script resolves the home of the current uid
  from passwd when `$HOME` is not owned by it (regression test in
  `tests/test_ensure_glab_config.py`). Verified inside the boxa Container by
  running the script with `HOME=/root`: `host:` became the Forge host and its
  section appeared. Needs an image rebuild on the host before the live proof
  above can pass; a `gitlab.com` entry that carries a token is kept by design
  (in-box login), so `glab auth logout --hostname gitlab.com` clears its `x`.
- 2026-12-26: Live proof after `boxa update` to `16e42d5` failed again in the
  `boxa` Container: the `gitlab.com` stub survived the restart. Root cause:
  glab writes the stub with an empty `token:` line and
  `ensure-glab-config.sh` took the mere key for a login. Fix: a foreign host
  counts as logged in only when its token has a value (`!!null <token>`, glab's
  form of a real login, is still kept). Two new tests, 26 pass. On a copy of the
  live config the stub is gone and `glab auth status` prints only the Forge host
  without an `x` line. Codex review clean in round 1 (`gpt-6.1-sol`, high,
  thread `01a2b37e-da26-7071-a70b-b9913368bf9d`). Still open: image rebuild on
  the host, then both live criteria above. The live config of the `boxa` Container
  was left as it is, so it can prove the second one.
- 2026-12-26, after push, `boxa update` to `ddb172d` and a restart of the `boxa`
  Container (its volume had the `gitlab.com` stub until then): the entrypoint
  removed the stub, `config.yml` has no `gitlab.com` and only the Forge host.
  `glab auth status` exits 0 with one host section and no `x` line, `glab api user`
  answers. Second live criterion proven. Open: the first one, with a fresh
  `playground`.
- 2026-12-26, `playground` on the host: it had no Container, so instead of
  `stop --clean` the owner was asked to remove only its glab volume and start it.
  Output in the Container: one host section `rep.gaiagroup.cz`, no `x` line,
  `glab api user` answers as the agent persona. First live criterion proven.
