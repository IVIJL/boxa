# 05 — Keep shared sessions while protecting automatic startup

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Implement the proven profile layout for an opt-in test installation.
Start Claude and Codex from two Containers and from the host without
letting a Container rewrite startup code on the host.

## Acceptance criteria

- [ ] Pass issue 02's refresh, history, absolute-path and concurrent-session suite. Preserve existing authentication and account selection across restarts without copying credentials into backups, pending proposals or logs.
- [ ] Protect automatic instructions even when stored under skills, agent hooks, managed policy, plugin and executable paths and status lines. Keep Container setup, wrappers, existing guard hooks and updates working. Verify CLI, T3 and Job launch paths independently.
- [ ] Reject cross-mount aliases and mixed old and new writable layouts before activation. Never silently stop another Container. Provide actionable compatibility findings and a reversible migration plan.
- [ ] Exercise an out-of-date Container and an unsupported profile layout. The existing installation remains usable. Document residual access to shared accounts and history.
- [ ] Demonstrate on opt-in fixtures that a rollback preserves the latest credentials, session state and user changes. No real account migration in this issue.
- [ ] An agent that tries to write a protected profile path learns the correct way at that moment. A PreToolUse hook answers Edit and Write on a protected path with a short instruction that names the exact `boxa-review submit` call, and matches Bash commands that name a protected path. The hook is guidance, the filesystem is the protection. It lives in the protected store, so a Container cannot remove it. Add no standing instructions to skills, `CLAUDE.md` or `AGENTS.md` for this. Measure what a Bash write that the hook misses shows the agent, and whether a hook after a failed command can add the instruction.
- [ ] Measure with real clients in a Container what `/plugin install`, `/agents`, a saved model choice and Codex project trust do when the write fails. These are client actions, no tool hook fires. Document short host steps for each, for the user and for a host agent, in `boxa` help and the docs. Verify whether Codex hooks can refuse a write before it runs and return text. Show that a plugin or agent installed on the host appears in every running Container without a sync step or restart, and state the client reload it needs.

## Blocked by

- [02 — Prove login refresh and history survive protected profiles](02-profile-proof.md)
- [03 — Review a proposed change in a host-only browser](03-host-review.md)

## Comments

Preserve ADR 0025's per-path consent, ADR 0028's launch-time injection and the existing Container identity and management hooks.

**2026-12-21:** The opt-in here means a voluntary test installation. The released default is protection for all Projects (issue 10). The approval of L3 covers Git only. The profile layout comes from issue 02.

**2026-12-21, later:** Issue 02 gives a conditional go for candidate P2 only. Do not start this issue before the host answers HP1 (how real host clients write protected names). A rename at the name makes P2 a no-go and returns the trade-off to the owner. The owner also has to accept that Container clients lose settings, plugin, agent and Codex config writes.

**2026-12-21, host:** HP1 passed for the tested clients and commands, HP2 matched the Container run. P2 is the technically verified candidate. This issue still does not start: the owner must first accept or reject the limits U01–U04 (Claude settings, plugin installs, agent definitions and Codex config cannot change from a Container and need a proposal approved on the host). Add `.claude/backups/`, `.codex/tmp/` and `.codex/memories` to the profile inventory. Repeat HP1 for each new client version and cover editors, startup and an old installation running alongside. Use a valid test marketplace registry, the `fake-mkt` seed entry is invalid for the real client. Do not change the login or permission mode without consent.

**2026-12-22, owner discussion:** Decisions on how P2 should feel, recorded as criteria 6 and 7. They do not approve P2 itself, issue 05 still waits for that.

- Guidance comes from a hook at the moment of the refused write, not from extra sentences in skills or instruction files.
- Plugins, agents and settings need no sync: every Container mounts the one host store read-only, so a host change is visible at once. Only the running client session needs its reload.
- Plugin installs from a Container: the owner chose the simple option. The install runs on the host, the Container shows the client's own error and the docs give the short steps. A Container command that asks the host to install a named plugin was considered and deferred until the gap shows in use, because the host would then run an install on an agent's request and the owner would approve a name and source instead of a diff.

**2026-12-22, owner decisions:** The owner approved P2 with the limits U01–U04: Claude settings, plugin installs, agent definitions and Codex config cannot change from a Container and need a proposal approved on the host. This issue is unblocked. The approval covers the layout for the opt-in test installation. It enables nothing on the live installation and approves no migration.

The owner also approved how `boxa review serve` starts: the launcher starts it when the first protected Container starts, with no systemd service. The Windows tool paths come from `wslpath`, so an automount root other than `/mnt/c` works. Both parts are a direction, not measured: prove the start under the CLI, T3 and a Job, a second launcher racing the first, a stale server after a crash, and `wslpath` with a changed automount root.

**2026-12-26, owner decision:** Coding with native Opus 5.6, final review by Codex `gpt-6.1-sol`. Start only after the test on a clean Omarchy, because this issue touches logins.
