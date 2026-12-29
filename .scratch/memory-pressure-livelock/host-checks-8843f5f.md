# H5 repeat on Docker Desktop in WSL2, 2026-12-29

[Plan and H5a](host-checks.md) · [Issue 06](issues/06-manual-emergency-stop.md) · [Failed attempt on cd287fa](host-checks-cd287fa.md) · [Earlier H1 to H4c record](host-checks-result.md)

**Pass for the WSL2 case that failed on cd287fa.** On `8843f5f29c11af0ffcb12c2d80745af364dd96d3` the real emergency CLI verified the translated mount, accepted cancellation, then stopped only the confirmed disposable Project. An ordinary start in its directory brought the same outer Container back with its data. This removes the specific H5 blocker for the feature review. Release approval is separate.

## Review before the host repeat

Codex checked the three findings on `d44116d` against `8843f5f`. Two one-off drivers in an offline Inner container used the real CLI on a pty and the doubles from `tests/test_stop_force_pty.py`. The original 18 scenarios passed in 3.531 s and ten additional scenarios in 2.575 s. They overlap the author's 51 tests. No second full run.

- A change of directory behind both paths at confirmation, including a change of device in both sources, blocked the stop. A permission change alone passed. A disagreement of devices or a truncated record before or after confirmation blocked the stop.
- A 2.8 s platform delay ended in refusal in 0.498 and 0.545 s in the two positions. A blocked table read through a FIFO gave 0.497 and 0.545 s. These copies had a 1.6 s total. Six device encodings made with `os.makedev` passed. A missing proof helper blocked a translated bind and left the direct bind usable.

## One disposable Project

Codex ran the owner-approved repeat from **14:40:22 to 14:46:09 CET**, 5 min 47 s of 30 min. Ubuntu 24.04 on WSL2, Docker Desktop client and engine 29.10.1, local Boxa image `305b1dc01648`, rootless Docker 29.10.2. The Project `boxa-h5-9210371` had a 2 GiB limit and no additional swap. Its isolated setup used a temporary HOME, test configuration, a private CA outside system trust, separate network, private volumes and an idle control service. The Project held disposable data only.

The candidate Lab function created the Project without opening the live Lab. The CLI, deadline library, proof helper and platform library in the temporary Git archive matched the checkout. The fixture disabled the detached notification and OOM sweeps in that archive. A Docker wrapper scoped operations, substituted private shared mounts and recorded calls. It verified the full ID and the test ownership label independently and only allowed a single emergency stop of that ID. It passed real inspect responses through unchanged. The call counts below describe the candidate, excluding the harness's independent checks. The fallback cleanup plan was a separate Docker client restricted to verified fixture resources.

The initial start returned 0 in 28.194 s. The harness paused immediately afterwards because system memory PSI full avg10 was above 1%. It had returned to 0.36% at the next inspection with over 13 GiB available. The control and original services were healthy. The trial resumed after recovery with the original limits. Sampled Project memory.events max, oom and oom_kill were zero. There was no induced pressure or attribution of the temporary increase to the Project.

## Evidence

| Step | Result |
| --- | --- |
| Real query | Matching replies by name and full ID. Verified name, ID, start, running state, hostname, both Project variables, 21 binds including the named inner Docker volume, auto false and final end. The Project source was translated, with the expected destination. |
| Local proof | One matching mount in 123 records. Its root was exactly the Project directory. Both paths were the same directory on ext4, device 8:80 (2128), same inode. The two-path stat took 2.981 ms before cancellation and 3.129 ms before confirmation. Five 9p records, none with extra spaces in the last field on this machine. |
| Cancellation first | Prompt after 0.304 s. It showed the folder, full ID, start and warnings. Typing a different word returned 1 and “No stop was sent.” One query by name. No stop, unchanged running ID, mapping, volume metadata, source marker, routes and certificates. |
| Explicit confirmation | Prompt after 0.304 s again. Typed the exact test name. Exit 0 in 2.350 s from invocation, about 1.94 s after confirmation (2.350 minus 0.415, rounded). Sequence by the candidate was inspect by name, inspect by full ID, one docker stop -t 10 by that ID, inspect by full ID. No exec, kill, removal or retry. |
| Result | The same ID remained in docker ps -a as exited, exit code 0, same StartedAt, OOMKilled false. All six Project volumes retained their names and creation times. Source marker, routes and TLS files were unchanged. The same alias was still mounted. The CLI listed skipped closeout steps and recovery advice. |
| Plain start in the folder | 7.963 s to shell and harness exit. One start, no run or removal. Same outer ID with a new StartedAt. The sentinel inside the history volume survived. All six volumes matched, including T3 with its path label. TLS key mode 0600, certificate, hostname, key match, metadata and routes verified. |
| Inner service | One isolated Compose probe with no network, restart policy no, 24 s configured grace and a one-second TERM handler. It recorded ready, TERM and end. After the plain start its original ID was still present, exited 0 without OOM. This is consistent with the PID 1 best-effort fallback. The force path did not invoke the Compose-aware cleanup and does not guarantee service grace or unsaved data. |
| Ordinary named stop | 2.773 s, exit 0. Ran the inner cleanup, reported stopping the Compose project and removed the outer object. The six volumes, routes and TLS files remained. |
| Return and cleanup | The same test Project was created again in 11.975 s with a new outer ID. The same sentinel, six volumes and inner image remained. Named stop with --clean returned 0 in 5.215 s, removed the outer object, all six volumes, routes and TLS files, and left the source marker intact. |

A check before the final clean initially expected the old Inner container record after the ordinary shutdown. It stopped the driver before the clean. The ordinary stop log and `scripts/shutdown-inner-containers.sh` confirmed that Compose teardown removes even exited records. The corrected check required an empty inner list, the original inner image and the sentinel. Only then was the clean run, once. This differs from the earlier successful restart after the emergency stop, which retained the Inner record.

## Cleanup and limits

- Removed five private substitutes for shared volumes, the test bridge, idle control, temporary tree, configuration and test CA including its key. A final query found no matching containers, volumes or networks. The existing development Boxa, DNS and Traefik retained their IDs, start times and limits. No live Lab restart, installed code change, credential use, model call, image rebuild, sudo, commit or push by the test. The installed clone stayed at `3c4e46d`.
- At 14:46:25 CET Docker Desktop still had nine WSL proxy mounts for deleted fixture paths. Eight were empty directories, one an unlinked 1,643-byte public test certificate. No private key. Left Docker-managed mounts alone. No manual unmount or WSL or Docker restart.
- This is a repeat of the previously blocked positive path with cancellation and recovery. The invalid-input and three non-Project controls on `cd287fa` remain separate evidence. No second Project under /mnt/c, remote context, extra distribution, macOS, native Linux, actual stalled engine, sustained pressure, real login, live T3 UI, bulk stop or active Agent-browser session. The last check and the Docker stop are still separate operations. No claim of atomicity or automatic prevention of memory stalls.
