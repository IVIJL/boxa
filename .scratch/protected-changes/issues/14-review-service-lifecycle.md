# 14 — Start and stop the review service with protected Containers

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

`boxa review serve` starts only by hand. Without it no proposal reaches the
owner and no rebase warning is sent. Make the launcher start it with the
first protected Container and make it end with the last one. No systemd
service (owner decision 2026-12-22).

## Acceptance criteria

- [x] The launcher starts `boxa review serve` detached when the first Container of an opted-in Project starts, from a terminal (`boxa`) and without one (T3). The server outlives the launcher process and the terminal.
- [x] Exactly one server runs. Cover two launchers racing, a server that is already running, and a stale lock or pid left by a crashed server. A second launcher neither starts a second server nor fails the Container start.
- [x] The server ends when no protected Container runs any more. It notices this itself, because a Container can end without `boxa stop` (crash, `docker stop`, WSL shutdown). Pending proposals survive and are announced again by the next server, as today.
- [x] After a WSL restart or a server crash while a protected Container still runs, the next launcher run for any Project starts the server again. State in the docs that until then no notification is sent, and show the missing server in `boxa review` status output.
- [ ] Windows tool paths come from `wslpath`. Prove it with an automount root other than `/mnt/c`.
  Implemented: `platform._powershell` asks `wslpath -u` for the System32 location when `powershell.exe` is not on `PATH`; the `/mnt/c` fallbacks are gone. Proven here only with a stand-in `wslpath` (automount root `<tmp>/win/`), because no real one exists in the Container. Host test 14, step 4: the real `wslpath` gave the path without Windows directories on `PATH`, but only with the default root `/mnt/c`.
  Exception, left open: a changed automount root with the real `wslpath` was not run, because it needs `wsl --shutdown` (step 6, skipped by the kickoff of the host tests).
- [x] A failed server start does not block the Container start. The launcher says that reviews and rebase warnings are not delivered and names the command to start the server by hand.
- [x] Host run on WSL2: start from the CLI and from T3, the race, the crash case and the end with the last Container. Update `docs/review.md`, which still says the server does not start automatically.
  Host test 14, steps 2 to 5: CLI and T3 start, races of two and of eight, `kill -9`, the end 5 to 6 s after the last Container. `docs/review.md` is updated. Exceptions: a real WSL restart was skipped, and the terminal was ended with SIGHUP, not by closing the window.

## Blocked by

None — can start immediately. The tests can use a stand-in for "a protected Container runs"; the real Container comes from [issue 13](13-launcher-wiring.md).

## Comments

**2026-12-22:** Split from issue 13 at the owner's triage. The start rule and `wslpath` are the owner's decisions recorded in issue 05, as a direction that was not measured.

- Owner decision 2026-12-22: the server ends with the last protected Container. That the server watches for this itself is the orchestrator's recommendation.
- The decision text in issue 05 also names "a Job" as a launch path. A Job runs inside a Container that already exists and starts none, and neither the owner nor the orchestrator knows what the agent that wrote it meant. Left out on the owner's word until a real case appears.

**2026-12-22, implementation (issue 14, not reviewed):** The launcher starts `boxa review serve --until-idle` detached and the server ends by itself with the last protected Container.

- Recognition: the launcher adds the label `boxa.git-protection=1` to a protected Container (`launch.protection_mounts`, the one place; also in the plan as `required_label`). The server asks the host engine `docker ps -q --filter label=boxa.git-protection=1`. Docker cannot change the labels of an existing Container and the agent's engine is the inner one, so the agent can neither add nor remove it. `protection::container_complete` now also requires the label: a Container created by issue 13's code (`f06e8d4`) without it is recreated when stopped and refused with `boxa stop` when running.
- New `scripts/review/lifecycle.py`: `server.lock` held (flock) by the running server for its whole life; a server counts as running only with the lock held and a `server.json` naming a live pid, so a lock file or `server.json` left by `kill -9` (also with a reused pid) does not count. `lifecycle.lock` serializes a launcher's look-and-start with the server's decision to end; an ending server removes its `server.json` under that lock before it lets go of `server.lock`, and a newly launched server waits up to 15 s for that lock. `ensure_server` starts nothing without a policy file or without a running protected Container; otherwise it spawns `scripts/review.sh serve --until-idle` in its own session, stdin `/dev/null`, stdout and stderr to `server.log` in the state directory (previous log kept as `server.log.1`), cwd the state directory, and waits up to 20 s for it to report ready.
- Server (`cli.cmd_serve`): with `--until-idle` it checks every 5 s under `lifecycle.lock`; no protected Container, or `docker ps` failing 3 times in a row, ends it and says that pending proposals stay. A server started by hand runs as before. New `boxa review status`: server running or NOT running (with the delivery consequence), number of protected Containers, pending proposals; exit 1 when the server is missing while a protected Container runs or `docker ps` fails, with `boxa review serve` named.
- Launcher (`lib/protection.sh`, `docker-run.sh`): `protection::ensure_server` (no-op without a policy file, `|| true` under `set -e`) runs from `protection::after_start` for every Project (create and restart, protected or not, after the rebase check for a protected one) and on every attach (`attach_to_container`, including T3 and the picker, and `attach_ide`). So the next launcher run for any Project brings a missing server back. A failed start prints `boxa: WARNING: the review server did not start (<reason>).` and `Proposed changes and rebase warnings are NOT delivered until it runs. Start it by hand: boxa review serve`; the start goes on.
- `platform.py`: PowerShell comes from `PATH` or from `wslpath -u 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'`; the fixed `/mnt/c` fallbacks are removed.
- Docs: `docs/review.md` (new "When the server runs", commands, `wslpath`, not verified list, removed "does not start automatically"), `docs/protected-git.md` (label and server start in "Turning it on").
- Tests: review suite 265 (241 before), all pass, 0 skipped. New `tests/test_review_lifecycle.py` (19): real spawned servers with a stand-in `docker` on `PATH` (detached session, no tty, stdio on the log, cwd; 8 racing launcher processes start exactly one; `kill -9` with stale lock, `server.json` and a reused pid; end with the last Container and restart; the previous log kept), in-process serve (the end decided under `lifecycle.lock`, pending proposals announced again by the next server, a failing engine ends it, a launched server waits for an ending server's lock, a manual server is refused quickly and never idles), `ensure_server` (nothing without a Container or a policy, failures reported not raised), status output, and on the real inner engine: the label filter finds only the labelled Container and `docker rm -f` of it ends a real server. `tests/test_review_launch.py` +5 (41): start from a real pty that outlives the closed terminal and ends with the last Container, a T3-mode start through pipes that returns while the server runs, an attach or start of an unprotected Project brings a killed server back, no server without a protected Container, a failed start (state directory a symlink) and a failing helper under `set -e` do not block; the label in the plan and in `container_complete`. `tests/test_review_notify.py`: the `/mnt/c` test is replaced by a stand-in `wslpath` with root `<tmp>/win/` through to `RealPlatform.warn`. Mutation runs, each killed by at least one test: no new session, inherited stdio, no lifecycle lock in the launcher, no lock probe, no lock in the end decision, `server.json` not cleared under the lock, no ensure in `after_start` (both branches), in `attach_to_container`, in `attach_ide`, no label, no label check, `/mnt/c` instead of `wslpath`, `--until-idle` ignored, silent failure, no `|| true`, start without a Container, status always 0, manual start waiting 15 s.
- Shell suites pass: `resource-convergence`, `help`, `shared-config`, `auto-mode-args`, `blocked`, `dns-status`, `doctor-retired-codex-delegate`, `emergency-pid1-shutdown`, `forge`, `keep-awake`, `mac-claude-bin`, `mkcert-container-trust`, `oom-sweep`, `port-conflict`, `remove`, `ssh`, `stop-all`, `test_agent_context`, `test_ensure_agent_identity`. `shellcheck` clean on `docker-run.sh` and `lib/protection.sh`.
- Found, not fixed (predates this issue, not in scope): `test_review_session.Decisions.test_missing_or_foreign_csrf_refused` fails about 1 run in 16, also on `HEAD` without this change: its "foreign" token replaces the last hex digit with `0`, which is the real token when that digit already is `0`.
- Deviations and decisions for the owner:
  - With a policy file, every launcher start or attach of any Project now runs one more Python process and, when no server runs, one `docker ps`. Without a policy file nothing changes (tested: no Python, no Docker call, no process).
  - T3 opening an already running Container does not run the launcher (`scripts/t3.py` only calls it to start a stopped Container), so after a server crash T3 alone does not bring the server back; the next `boxa` run or a T3 start of a stopped Container does. Not changed here; adding a call to `scripts/t3.py` is a small follow-up if wanted.
  - `boxa review status` is a new command; the criterion only asked for the missing server in status output.
  - A failing `docker ps` ends the server after three checks (about 15 s), on the reasoning that no Container runs without a reachable engine.
  - The server checks every 5 s, so it ends up to about 5 s after the last protected Container.
  - The Windows location of PowerShell is assumed on `C:`; without `powershell.exe` on `PATH` and without `wslpath` there is no notification (logged as before).
- Waiting for the host: criteria 5 and 7 (`.scratch/tmp/handoffs/host-test-14.md`): the start from `boxa` and from `scripts/t3.py` on WSL2, closing the terminal window, two real launchers racing, `kill -9`, the end after `docker stop`, a DANGER toast from a server without Windows directories on `PATH`, and (only with the owner's consent, it restarts WSL) a changed automount root.

**2026-12-22, final review of the batch 13-15:** Codex final review of `0f77811..HEAD` (`gpt-6.1-sol`, effort high, thread `01a29e35-e17b-7b81-8064-4a2953ba1033`): round 1 found one P2, round 2 clean. The P2: a relative `BOXA_REVIEW_POLICY` was resolved by the launcher in its own directory and by the detached server in the state directory, so the server found no policy and ended. Fixed in `cae73c4`: the launcher passes the resolved state, inbox and policy paths to the server; one new test fails without the fix; the review suite is 274 tests. The issue stays `in-progress` until `.scratch/tmp/handoffs/host-test-14.md` passes (criteria 5 and 7). Open owner decisions: T3 opening an already running Container does not go through the launcher, so it does not bring a crashed server back (a small call in `scripts/t3.py` would); with a policy file every start or attach of any Project runs one more Python process; PowerShell is assumed on drive `C:`.

**2026-12-25, closed on host evidence:** host test 14 passed (`.scratch/tmp/handoffs/host-test-14-result.md`, code of `cae73c4`). One criterion stays unchecked with its exception: another automount root is proven with a stand-in `wslpath` only.

**2026-12-26, owner decision, implemented:** Opening a Project in T3 or T3 Lab whose Container already runs starts a missing review server too (`t3.ensure_review_server`, the launcher's own `protection::ensure_server`). A new agent session in an open Project does not look, because it would cost one Python process each time. Tests in `tests/test_review_lifecycle.py` (killed server, failed start, no policy), `tests/test_t3.py` and `scripts/t3-host-lab/test_routing.py`. Not run on the host.
