# 12 — Build, install and roll back a T3 Lab web client in isolation

Status: done

## Parent

[Proposed ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) ·
[ADR 0039](../../../docs/adr/0039-t3-host-lab.md) ·
[Issue 01](01-restrict-thread-cooperation.md) ·
[10](10-fork-context-prototype.md) · [11](11-fork-send-prototype.md)

## What to build

Show that one prebuilt web client containing the context and send modules
can be delivered to a clean Lab without compiling anything on the receiving
machine. Use **0.1.18 only** with the matching official Linux x64 T3 server.
The experiment ends with a local package, a disposable installation and a
tested return to the existing client. No live upgrade.

Read the [context results](../proof/fork-context/README.md),
[send results](../proof/fork-send/README.md) and
[isolated server rehearsal](../proof/port-0.1.18/README.md). Inspect
`scripts/t3.py` and `scripts/t3-host-lab/launch.py` for the pins, private
runtime and installation checks. Keep the existing proofs and product files
unchanged. Put the small replay scripts, tests, sample metadata and report
in `.scratch/t3-boxa-collaboration/proof/client-delivery/`.

### 1. Build twice from clean inputs

- Reuse the verified commit, lockfile, toolchain and final reviewed patches
  from 10 and 11. Verify their checksums, apply context then send strictly,
  and record all inputs including settings and the build environment. Use
  two independent clean build directories in sequence. Reuse verified
  downloads if needed. Never copy a previous build output into the next.
- Compare file lists, content digests and packaged bytes. Separate archive
  metadata from generated asset differences. If unequal, identify what
  varies and whether the same inputs can reproduce a release. Keep a
  manifest for each run. Do not mask differences by excluding changed files.
- Investigate the 175 of 1,118 identical files in 10 separately using a
  clean **unmodified** source build versus the official client. Bound the
  investigation to build settings, visible features and representative
  differences. Record T3 Connect and other feature defaults. An unexplained
  divergence can remain a release blocker without blocking the other tests.

### 2. Package and install

- Package the static client with version information and notices. Record the
  matching server version and archive digest, local inputs, client digest,
  file sizes and build instructions. No personal settings, credentials,
  developer profiles or dependency tree in the distributable.
- Simulate delivery from a local release directory. Supply the expected
  digest and compatibility information independently from the package.
  Install in a disposable HOME using only the intended runtime dependencies.
  Demonstrate the receiving installation works with no build toolchain.
- Stage a complete candidate, check it, then switch the selection atomically
  while stopped. Keep the previous working pair. Repeating the same install
  must be harmless. Verify required Lab modules and per-install settings.
  No double application of `web_hooks.py`, legacy send handlers or wake calls.
  No change to a running Lab, provider configuration or server binary.
- Cover truncated or changed bytes, a wrong server version, missing assets,
  missing Lab configuration and interrupted staging. The previous working
  selection must remain usable, with no silent switch to stock T3.

### 3. Prove what a user would receive

- Start the **packaged** client with the official pinned server in isolation.
  Use an empty disposable profile, local loopback only, synthetic threads,
  fake providers and a controlled picker. Use distinct web and picker origins
  and the real bridge. Inspect what is actually served. A dev server or
  source-only tests do not establish this.
- Show a cold install and a transition from the current 0.1.18 Lab client
  to the candidate and back on the same server version. Check an existing
  thread, a Settled thread, message, attachment and preferences across each
  switch. Confirm the original server digest and the selected client after
  restart. No schema migration or downgrade.
- In the rendered package, prove the Claude panel at 150k, one wake and one
  native send with an image, preservation of a draft on refusal and HOST
  mode selection for Claude and Codex. Check the actual synthetic dispatch.
  Include a permission downgrade during a delayed send. No real model API.
- Identify features missing from the two-module client. Record any changes
  in mode persistence, preheat, sleep notice, picker outage and reconnect.
  The known upstream Auto balance test failure is a baseline observation,
  never a blanket allowance to ignore new failures or interrupted tests.
  Do not port the terminal, sidebar or other features in this issue.

### Isolation and memory

Work inside the existing Boxa Project. Run downloads, builds, browser tests
and the installation rehearsal in disposable Inner containers. Keep the
Allowlist. Disconnect external networking after dependency preparation.
Use no real account, live data, host socket, active Lab ports or mounted
production installation. Keep one upstream checkout at a time. Remove only
your own temporary sources, containers, archives and build outputs after
recording results. No public fork, CI run, publishing, changes to the real
installer, commit, push or live restart.

Read [the incident](../../archive/2026-12/memory-pressure-livelock/issues/01-bound-inner-workloads.md)
and [11's runner](../proof/fork-send/run.sh). Serialize expensive work across
the entire Project, including checks and builds. Keep the shared replay lock,
one test worker, bounded CPU concurrency, in-container timeout and monitoring
of the outer Container's Effective memory usage. On this machine stop your
own step at 8 GiB or earlier. If monitoring fails or memory pressure
persists, stop the owned step and report the last reliable sample.
Lower the budget on a smaller Project. Check for surviving workers
before continuing. Inner Docker flags alone were
ineffective. If headroom is insufficient, record the blocked check, reduce
the scope or propose a larger builder. Do not raise limits or retry unchanged.

## Acceptance criteria

- [x] Two clean builds and the separate stock comparison have documented inputs, outcomes, resource peaks and remaining reproducibility gaps.
- [x] A prebuilt package installs without compilation. Compatibility and integrity failures leave the previous selection usable.
- [x] A clean installation, same-version switch and rollback are exercised with the real server, packaged assets, browser and synthetic data. Report what was simulated.
- [x] Record replay commands, sizes, digests, behavior differences, review findings, cleanup and a go/no-go recommendation in `proof/client-delivery/README.md`. Include the smallest next step, estimated builder requirements and any checks still needed on WSL or native Linux.
- [x] Complete `/cr` in the Boxa, check only proven criteria and update this issue and the dashboard. Do not close related issues or change ADR status.

## Blocked by

None. Independent of 03–09, the current Lab permission report and the
memory design. A reproducible negative result can complete the experiment
with evidence of the failure and its consequences. An environment blocker
alone leaves affected checks open.

## Comments

2026-12-27 — The owner requested an isolated proof of build and delivery.
This issue alone is assigned to the next Claude session. No live rollout.

2026-12-27 — Done. Results and recommendation are in
[proof/client-delivery](../proof/client-delivery/README.md). Two clean builds
gave the same archive byte for byte, and unmodified source reproduces the
official client. The package installs without a compiler or Node, runs with the
official server and rolls back to today's Lab on the same data. 36 installer
tests and the complete browser run passed. Codex review (`gpt-6.1-sol`, high):
four findings in the first round, all fixed, the last round clean.
Go for the delivery path, no-go for a trial with this client: a lower permission
choice in a Boxa returns to Full Access after the switch or in a new tab. Smallest
next step: keep that choice in T3's own draft. The run also confirmed the Lab
report in [t3-lab-permissions 01](../../t3-lab-permissions/issues/01-honor-lower-mode-on-send.md)
for Codex on HOST. It stays open. Open too: real Boxas, WSL, native Linux and the terms for
publishing. Containers, sources and archives are removed. Nothing is committed.
