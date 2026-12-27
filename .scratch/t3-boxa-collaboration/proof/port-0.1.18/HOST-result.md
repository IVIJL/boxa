# WSL host rehearsal of T3 0.1.18

2026-12-27. The host checks that can run alongside 0.1.16 passed.
The [production move](HOST.md) still requires a release and an agreed
interruption. The live server kept serving 0.1.16 throughout this run.

The candidate was the uncommitted port on top of `0689c90`. The installed
Boxa was `7344d45`. Both revisions had the same T3 integration before the
port. The tested launcher and client patcher had these SHA-256 digests.

| File | Digest |
| --- | --- |
| `launch.py` | `949295b43a53a58714bf90c9eb326a27c6a57bca5c0b594225d71abfac558a1a` |
| `web_hooks.py` | `3edd05694446248f0289f01546761e5e908cbd8294a779aa5b52d1d75d5e0713` |

## WSL and Windows

- Built a separate installation under a temporary HOME. The pinned
  download, asset checks, `--prepare`, `--check-install` and another
  `install --lab --no-shortcut` passed. Desktop settings, preferences,
  routes and the test installation's settings stayed byte-identical.
- With the real environment ID in the test HOME, the candidate startup
  guard recognized the running 0.1.16 descriptor and refused the start.
  The candidate never started a second server on the host.
- With the checkout mounted in its existing Project Container, the
  candidate checked the mount and identity. Both providers returned their
  versions through the Container wrappers. Both HOST wrappers also
  returned their versions in the temporary HOME. Claude Code was 2.1.357
  and Codex CLI was 0.180.0. No prompts or sign-in tests.
- The terminal wrapper reached the intended Container and directory.
  An interactive PTY reported zsh 5, the correct hostname, the Project
  root and the node user, then exited cleanly.
- WSL discovered Chrome, Explorer, VS Code and Zed. The private adapters
  were generated. WezTerm was installed. Start and taskbar shortcuts
  targeted WSL Lab with existing icons. This machine had no matching
  desktop shortcut. No GUI was driven.
- The native PowerShell hold acknowledged the request and exited on
  stdin close. The running Boxa daemon went from zero holders to one
  and back to zero after its configured idle grace (default 120 seconds).
  Immediate disappearance after idle would be the wrong test for this
  daemon. A real long-running turn on 0.1.18 remains untested.

## History and recovery

Used SQLite's online backup API against a read-only connection. The
disposable input included the copied database, environment ID, attachments,
settings, routes and preferences. It excluded provider profiles, secret
files, logs, owner database and runtime locks. No scheduled tasks, pending
Settle scripts or active runs were present. The isolated test ran the
actual patched servers with a temporary filesystem, no network, no host
Docker socket and no mounted working checkouts.

- Two 0.1.18 starts migrated schema 135 to 185 once. The Lab produced
  one pre-migration backup. The copied input files matched the backup
  by digest, excluding SQLite's transient sidecars.
- The full set of Project and thread identities, titles, modes, model
  selections, Settle fields, message texts and attachments, run IDs and
  statuses, environment, settings and routes matched after both starts.
  SQLite quick checks passed. Both servers served the patched web client.
- Moving the migrated copy aside and restoring the backup let the real
  0.1.16 server reopen schema 135. The same comparisons passed.
- Three inactive legacy per-Project T3 volumes contained databases.
  Archived them read-only outside the checkout, verified the checksums
  and restored their database inputs into isolated temporary storage.
  The standard 0.1.18 binary migrated all three. One scratch root moved
  with the artificial base directory. Repeating at the original
  `/home/node/.t3` path in temporary storage preserved it exactly.
  Legacy volumes still need manual backups if changed before rollout.

No live data was migrated. The rehearsal copy was discarded. The live
Lab still needs the automatic backup at first start of the new release.

## Remaining checks

Follow [HOST.md](HOST.md) after publication and owner approval. Recheck
the installed revision, disk space and active work at that time. The
live picker smoke test can open Projects and start Containers. It has
not run against a deployed 0.1.18. Neither have real provider turns,
sleeping Project wake, model tool lists, in-app terminal and editor
buttons, Chrome launch, shared web pairing and Project visibility, or
the final shutdown. The latter ends the Lab and all Boxas. Obtain
agreement on the interruption, model usage and shutdown first.
