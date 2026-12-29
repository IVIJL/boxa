# H4b repeat and H5 on WSL, 2026-12-29

[Host plan](host-checks.md) · [Earlier run on 4de4096](host-checks-result.md) · [Issue 11](issues/11-coordinate-start-and-clean.md) · [Issue 06](issues/06-manual-emergency-stop.md)

Candidate `cd287fa55fa531e73315a95eeefb072c83113202`. **H4b repeat passed. H5 failed before confirmation on an actual Project.** The emergency command refused a valid Boxa in every attempt on this host. It sent no stop. Keep release approval open.

## H4b — the running Container that a clean is shutting down

One disposable Project, started via the candidate Lab function. A local Alpine Compose service with networking disabled recorded receipt of TERM, waited 13 s, recorded its end and exited. Its configured grace was 24 s. The outer Container remained running and the active owner and lock entries, including the generation, were the same before and after each attempt below. All three attempts finished within 1.69 s of observing TERM, before the service's end marker.

| Attempt during clean | Elapsed | Evidence |
| --- | ---: | --- |
| New CLI by directory in a separate pty | 0.400 s | Exit 1, deletion named, manual retry, no shell |
| New CLI by name from outside the directory in a separate pty | 0.404 s | Exit 1, same refusal and retry, no shell |
| Candidate Lab in another process, `projects.regular_container(root, wake=True)` | 0.261 s | Czech refusal, no ready ID or identity exec. The test driver maps ControlError to 75. |

No exec, update, start or removal by these three callers. The clean itself exited 0 in 17.286 s from invocation. The event file recorded ready, TERM and end in order. All six Project volumes, routes, TLS material and the outer object disappeared. The test source marker stayed. The three negative H5a fixture checks below used the free name and fully released it. A fresh manual retry via the Lab function then took 11.652 s. All six volumes existed again, including T3 with the correct path label. A new certificate chain and hostname, public/private key match, private key mode 0600, metadata, TLS file and both websecure routes passed. The old persistent sentinel was gone as expected after clean. Ordinary CLI attach took 1.322 s and a second Lab wake took 0.438 s on the same ID.

- **Controls.** During a held start at rootless Docker setup a real zsh ran the node user check, exit 0 in 1.286 s on the same Container. With the setup complete, three interleaved pty attaches each took 1.285 / 1.281 / 1.284 s on `4de4096` and 1.284 / 1.284 / 1.284 s on `cd287fa`. Both medians 1.284 s. Times include a fixed 250 ms test delay, wrapper, command and shell exit. No observed regression in this small sample.
- **Test preparation error.** On the first attempt I waited for a prompt. A named `boxa stop <project> --clean` already acts on the explicit request. Only the picker branch at the end of the command asks for that name. The driver timed out and closed its pty during cleanup. The object and two volumes had been removed, four remained. I verified ownership and no live owner group, then recreated the same test Project. Its six volumes, TLS and service were checked again. The old lock entry pointed to a dead owner and did not block the next start. No manual lock edit. The measured trial above followed the TERM marker and ran to completion. The initial incomplete trial is excluded.
- This is the targeted repeat, not a repeat of every older H4 check. It covers entry after the deletion lock is held, not a deletion starting after a successful check. No real model, message, browser or live Lab was involved.

## H5 and H5a — real Project rejected

Docker Desktop client and engine 29.10.1 on Ubuntu 24.04 in WSL2. The real emergency command in a pty returned 1 and the following reason. The wrapper recorded one candidate query by name on each attempt and no stop, kill, removal, exec or second query. The harness independently verified the same running ID and unchanged resources.

```text
UNVERIFIED: boxa-boxa-p0-check is not verified as the Container of the Project boxa-p0-check: the Project path is not mounted at the same path.
  No stop was sent.
```

| Valid Project from | Attempts before the prompt | Outcome |
| --- | ---: | --- |
| Candidate Lab function, including after clean | 3 | All refused in 0.183–0.187 s |
| Candidate CLI, including an explicit WSL distribution and a start without a test CA | 3 | All refused in 0.182–0.185 s |

The exact force template by name and full ID matched for each checked running object. ID, name, true start, state, hostname, both expected Project variables, `auto false`, final `end` and named inner Docker volume were present. The template reported every bind. The only required match it lacked was the literal source of the Project directory. A time series on a new Lab start already showed the translated form right after creation and on all 12 samples through 7.68 s, then after setup. Varying the environment of the read did not change it.

### Why it refused

In `docker-run.sh`, `_boxa::stop_force_read` counts only an exact `bind "<path>:<path>"`. The real destination was the expected absolute path. Docker Desktop reported this source instead. Values here are redacted.

```text
BOXA_PROJECT_HOST_PATH=<absolute-project-path>
bind "/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/Ubuntu-24.04/<64-lowercase-hex>:<absolute-project-path>"
bind "boxa-boxa-p0-check-docker:/home/node/.local/share/docker"
```

- The corresponding `.Mounts` record was a writable bind to the expected destination, with the same translated source. The directory in the Container showed the correct witness and path variable during an independent diagnostic. This diagnostic is not part of the emergency command.
- **Local observation for a possible fix.** The Docker-side source was not a path in the calling distro. Its counterpart `/mnt/wsl/docker-desktop-bind-mounts/Ubuntu-24.04/<same-component>` was a mount point in the calling distro's `/proc/self/mountinfo`. The root field matched the Project path. The alias was a directory, not a symlink. It had the same device and inode as the Project directory (`-ef`), different from the parent. During final ordinary cleanup, before stop and after exit but before removal, the alias was still a mount point for the same directory, the bind list was unchanged and StartedAt was unchanged. These were independent read-only checks, not a change to the validator. The path pattern alone does not establish identity. No claim about other installations, remote contexts, native Linux or macOS.
- **Blocked outcomes.** No interactive cancellation or typed confirmation on a verified running Project, no actual emergency stop or timing of it, no test of its retained stopped object, skipped closeout, Inner service recovery or restart of the same ID. A sentinel in the private history volume survived ordinary stops and re-creation, which is not evidence for emergency recovery. No fallback to a different emergency command or relaxed validation.

### Refusal controls that passed

- An absolute path, an omitted name while inside the directory, a mix with `--clean`, a mix with `--all` and no terminal all returned 1 before any Docker call. No bulk operation was run. Inside the disposable Container with both Project variables absent, the identity file alone triggered the host-only refusal. The Docker double there saw zero calls.
- With the same unused test name, three separate disposable Alpine controls were rejected after a single name query. The name without Boxa marks failed at the hostname, a created object with no start at the zero time, and an auto-removing object at `--rm`. None reached confirmation or changed state in response to the command. The latter two reached later validation steps than the normal Boxas. The observed translation is not asserted for every bind on the machine.
- Before live testing, `tests/test_stop_force_pty.py` passed 32/32 on this revision using doubles in an isolated offline Inner container, 23.651 s. My first archive omitted `config/` and ran zero tests. The corrected archive included it. No daemon outage or actual memory exhaustion was induced.

## Isolation and cleanup

- 13:08:46–13:20:36 CET, 11 min 50 s of the 30 min fixture budget. Operator Codex, with owner authorization for named clean, emergency stop and cleanup only on the disposable Project. Separate temporary HOME, test configs, TLS CA, Docker network, test volumes and a separate idle control service. Local Boxa image `305b1dc01648`, 2 GiB test Project limit, rootless inner Docker 29.10.2. No installed image, code, Docker settings, system trust or login changes.
- Used temporary Git archives of the launchers. A scoped Docker wrapper redirected shared mounts, restricted operations, recorded calls, held setup for the attach control and checked ownership by full ID and test label. It did not rewrite inspect output. It allowed no emergency stop without the explicit test permit, which was never created. Notification and OOM background sweeps were inactive in the temporary copies. No live Lab restart, desktop interaction, sudo, paid queries or user Project changes.
- The final ordinary named clean took 4.079 s and removed the test Container and all six Project volumes. Test routes and certificates were gone. After checking references, removed the five private substitutes for shared volumes, bridge, idle control, temporary tree including CA key and scripts. Zero matching Docker containers, volumes or networks. Unrelated Boxa, DNS and Traefik retained their IDs, start times and limits. Sampled Project OOM and max counters were zero. No test of a frozen engine.
- At the post-cleanup check Docker Desktop still had nine WSL proxy mounts referring to deleted paths. Eight were empty directories, the other the unlinked 1,643-byte public test certificate. No private key there. Left these Docker-managed mounts alone. No manual unmount or reset of Docker Desktop or WSL.
