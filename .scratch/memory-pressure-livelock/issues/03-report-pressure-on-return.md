# 03 — Report memory stalls to both agents when a tool returns

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Extend [the memory hook](../../../scripts/hooks/boxa-memory-context.sh)
with a pure sample comparison and fixtures in [memory-context.sh](../../../tests/memory-context.sh).
Reuse the existing per-session state and hook delivery for Claude and Codex.
Show a brief, deduplicated report even after usage has fallen and no process
has died. Describe the observation interval and a safe next action. No
monitor, new CLI call, sleep, model request, PID 1 edit or intervention.

## Acceptance criteria

- [x] Capture baseline silently on SessionStart. For valid intervals compute monotonic elapsed time, local and system PSI full deltas in microseconds, local max and OOM deltas. Label a hierarchical fallback and missing data. Compare MemAvailable and SwapFree when available. Preserve existing behavior without PSI.
- [x] Distinguish probable local contention, wider pressure, mixed evidence and unknown. Report elapsed and accumulated stalled time, without inferring continuous duration, ownership or WSL attribution from two snapshots. A long tool with a severe interval can report after recovery.
- [x] Document testable signal thresholds. Use the incident and healthy fixtures from the [baseline](../evidence-wsl.md). Cover warm cache, large flat counters, rising max alone, CPU-only, brief spikes, no swap, local stalls below 80%, mixed and system-only signals, reset, invalid elapsed time and suspension. No warning from an old total alone.
- [x] Quiet success stays builtin-only. Use bounded private per-session state. Test old state, concurrent sessions, malformed values, missing fields, recovery, deduplication and a second incident. Keep the existing 80/90 bands, rearm below 75%, OOM reporting and agent JSON intact.
- [x] Exercise both hook consumers with synthetic data. Report which invocation paths are actually wired. Avoid adding hook events or changing user settings implicitly. Document that a hung tool cannot receive this notice until it returns.

## Blocked by

None — can start immediately.

## Comments

2026-12-28 — [Live observation research](../monitoring.md) is a separate experiment. Keep ordinary working commands quiet. No arbitrary claim of sub-second detection from this hook.

2026-12-28 — Implemented, uncommitted on `3c4e46d`, status stays `in-progress`. Criteria 1–3 are proven by 202 jq-free checks in one offline `debian:bookworm-slim` Inner, 18 s of the shared test budget, `bash -n` and `shellcheck -x` clean. Criteria 4 and 5 are open: the image has no `jq`, so the 27 `e2e-jq:` cases that deliver the agent JSON for Claude and Codex failed there with `jq: not found` and are **unverified**. No workaround was used. They need one run where `jq` exists. Wired paths today: SessionStart and PostToolUse for both agents through `managed-settings/`, served from the copy baked into the image, so nothing changes before a rebuild.

Thresholds (`MEMHOOK_STALL_*`): at least 3 s of full stall and 20 % of the interval, or 30 s at any share. Intervals over 2 h are discarded as possible suspension. Rearm after 15 s in total below 5 % stall. For review: the silent path rewrites the fixed 257-byte state in place, two hooks of one session at the same moment can report twice, short tools each under 3 s of stall do not add up, rearm ignores `max` and so differs from the P0 test parameters, CPU-only is covered only as an ignored file, and the cost of the extra reads per tool call was not measured. New glossary entry **Memory stall report** in `CONTEXT.md` and a section in `docs/memory.md`.

2026-12-28 — Independent review. The 27 `e2e-jq:` cases passed, 229 of 229 in total, on the hook with SHA-256 `7a3d5cb8a86000…`, which is the working copy before the fixes, run as a file for Claude and through `sh` for Codex, no model call. One finding (P4, same cause as S3): a missing `oom_kill` counter is read as zero. The sequence 2 → missing → 2 reports the two old victims again, and with the counter missing at both ends of a stalled interval the report claims no OOM kill happened. Criterion 1 is unchecked for the missing-data label, 4 stays open for OOM reporting, 5 waits for a rerun with `jq` after the fix.

2026-12-28 — P4 and S3 fixed, uncommitted on `3c4e46d`, hook SHA-256 now `677fd268827ff6…`. A missing, unreadable or malformed `oom_kill` is no longer a zero: the reader returns empty, the comparison gives `unknown`, which never reports kills and never resets the stall baseline. The state keeps the last valid count and marks a gap with `oom_gap=1`, old state files load unchanged and the record stays 257 bytes. The stall report then says "OOM kills in this project in that time: not measurable." and an OOM report after a gap says "since the kill counter was last readable, possibly before the last tool call". `MEMHOOK_STALL_*` and the hook events are untouched. Proof: `tests/memory-context.sh` 277 of 277 in one offline `debian:bookworm-slim` Inner, 250 jq-free and 27 `e2e-jq` with the Box's `jq` 1.7 passed in on stdin, 5 s of the fix batch's test budget. 48 new cases: 2 → missing → 2 stays silent for an absent key, an empty or malformed value and a missing file, 2 → gap → 4 reports two once, a lower counter is silent, no baseline is silent, and a stall with the counter missing at either end never denies a kill. `bash -n`, `sh -n` and `shellcheck -x` clean. All five criteria are now proven with synthetic data.

Not verified: a live Claude or Codex session, a rebuilt image, a real cgroup without the counter, and the gap wording through the JSON envelope. Known limits: a false 0 saved by the previous hook can cause one repeat report after the upgrade, a reset during a gap is missed when the counter has climbed back, and kills before the first valid reading are never reported. The earlier review points (in-place state rewrite, no lock between two hooks of one session, short stalls do not add up, rearm ignores `max`) are unchanged by decision. A second independent check of the fixes is pending.

2026-12-28 — Second independent check: 277 of 277 repeated on hook `677fd268827ff6…`, the missing counter at both ends also through both JSON paths, the P4 cases no longer fail. Reopened for one new edge case (A, same as S3 of that check): the PSI interval and the OOM baseline can come apart. When pressure or uptime cannot be read at one tool return, the PSI interval start is kept while the stored kill counter moves on. Samples `1000 0 0 0 2` at SessionStart, `1030 0 0 0 3` with invalid PSI or invalid uptime (one kill reported, correctly), then `1060 40000 41000 500 3`: the stall report claims no process was OOM-killed over the whole 60 s. With the first counter missing the same claim is unfounded too. Criterion 1 is unchecked until the claim rests on a measurement over the same interval as the stall text. Also due here by the owner's decision: `docs/memory.md` and `CONTEXT.md` must stop promising an immediate OOM kill with swap off.

2026-12-28 — Edge case A fixed, hook SHA-256 now `8f9803a5540e1f…`. The stall sample carries its own kill counter in a new state field `sample_oom`, the last valid `oom_kill` at or before the start of the PSI interval, and it moves only with the sample. The older `oom_kill` field serves deduplication alone. The stall report says no process was killed only when `sample_oom` equals the current reading, says "not measurable" when the two cannot be compared, and says nothing about kills when the counter grew, because those have their own OOM message. A cgroup recreated while PSI or the clock was unreadable clears `sample_oom`. Old state loads, keeps its baseline, band and counter, and its first stall report says "not measurable". The record grew from 257 to a fixed 321 bytes, an old file is extended in place. `MEMHOOK_STALL_*` and the hook events are untouched. Proof: `tests/memory-context.sh` 336 of 336 in one offline `debian:bookworm-slim` Inner, 297 jq-free and 39 `e2e-jq`, 3 s of this round's test budget. 59 new cases: the three review samples with broken PSI and with broken uptime, a missing first counter, a reset inside the interval, recovery, old state, the fork-free quiet path, and the same sequences through the Claude and Codex JSON paths. `bash -n`, `sh -n` and `shellcheck -x` clean.

`CONTEXT.md` (Memory+swap limit) and `docs/memory.md` no longer promise an immediate OOM kill with swap off: the cap holds without swap, a kill can follow, not necessarily at once. The `docs/memory.md` part lands with the issue 04 commit, the file is shared. Not verified: a live Claude or Codex session, a rebuilt image, a real cgroup. Known limits: a cgroup reset hidden by an unreadable counter is missed when the counter has climbed back, and the stall text still says "since this session's previous memory check" although after an unreadable run the interval starts at the last usable one. Left for the owner: `docs/memory.md` line 13 ("fast, local, recorded kill") and ADR 0020 line 65 ("OOM-killed immediately") still carry the old promise.
