# 02 — Port the private Lab client to T3 0.1.18 in isolation

Status: done

## Parent

[ADR 0039, T3 Host Lab](../../../docs/adr/0039-t3-host-lab.md).

## What to build

Make the currently pinned Lab work with the verified Linux x64 build of
0.1.18 without modifying an installed Lab. Work in the Boxa checkout,
run development checks in its designated isolated environment and use
disposable data. Keep the original in-Container launcher working. This
slice has no dependency on delegation support.

Compare the pinned build at `0689c90` with the new release. Follow the
[isolated test procedure](../proof/port-0.1.18/README.md). Check `scripts/t3.py` (shared
version, SHA and release metadata), `scripts/t3-host-lab/launch.py`
(private runtime), `web_hooks.py` (HTML, import map, ChatView and
terminal), `projects.py` and `probe.cjs` (hard-coded 0.1.16 CLI).
Inventory remaining version assumptions, including the original launcher
and documentation. Review the actual web send and terminal paths before
updating any pins. A successful upstream server boot is insufficient.

## Acceptance criteria

- [x] Use the official archive and digest and keep an explicit version. Ensure every Lab helper uses the matching CLI with an empty cache and with both versions cached. Verify standard Boxa T3 version selection separately.
- [x] Check each replacement site and digest. Demonstrate success with the exact new assets, rejection of a changed or ambiguous input and no partial replacement of an existing runtime on failure. Keep the 0.1.16 baseline reproducible.
- [x] Prove fresh install and upgrade with a disposable HOME and state, one synthetic Project and both provider types. Compare environment, Project, active and Settled identities, messages, attachments, settings, provider routes and a backup restore using the original binary and original data. Never downgrade a migrated database in place.
- [x] Exercise picker, wake on first send, Compose preference, no duplicate send, No project, thread titles, mode/effort retention, host ceiling, Project routing, status, terminal input, editor shortcuts, keep-awake and controlled shutdown. Separate simulated tests from host-only checks.
- [x] Keep Boxa exclusions for both reserved T3 MCP registrations, including Claude settings updates. Check first use of a harmless command tool, not just discovery, for both providers. Preserve HOST tools and ordinary Container MCP profiles. Do not enable new providers or host Browser access.
- [x] Run focused tests and review. Document exact results, outstanding WSL or browser steps, backup coverage, restore rehearsal and the release procedure in a host handoff. No real accounts, paid turns, restart, live migration, installation, commit or push without a separate decision.

## Blocked by

None. Only the isolated port is ready. Deployment is a separate owner decision.

## Comments

2026-12-27 — The unmodified 0.1.18 server reopened empty threads. Current Lab refused the new HTML and both asset names changed. Never loosen the compatibility checks.

2026-12-27 — Port finished in isolation. [Results and limits](../proof/port-0.1.18/README.md), [host procedure](../proof/port-0.1.18/HOST.md). The exact pins and patches moved to 0.1.18, the replaced sites run as compiled code in `test_client.py`. Three problems found on the way are fixed. New helpers would have migrated the live database while the old server ran, so they now check the server version first. The first start on a new release copies the stopped data. T3 0.1.18 hands command MCP servers to Boxa agents through the host endpoint with the thread's bearer, so the filter drops any server pointing there. Not proved: Windows parts, real Containers, real logins and the shared web after pairing. Codex review clean. Nothing installed, committed or pushed. Editor buttons and keep-awake passed as unit tests only, their real run is in the host procedure.

2026-12-27 — [WSL host rehearsal](../proof/port-0.1.18/HOST-result.md) passed against copied history, including repeat startup and rollback. The live installation stays on 0.1.16 pending a release and agreed downtime.
