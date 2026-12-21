# Issue 02: Protected profile proof, result

Date: 2026-12-21. Container evidence, plus a host run of HP1 and HP2 on
the same day, see [Host evidence](#host-evidence-2026-12-21). Real
accounts, a real login and macOS did not run.

Question: can Boxa protect the executable and automatically consumed
inputs of the shared Claude and Codex profiles? The protection must
keep the shared login refresh and the shared history of ADR 0002, and the
absolute path parity of ADR 0004.

Short answer: **P2 protected store is the technically verified
candidate.** The other candidates are no-go. P2 keeps every login,
history, T3 and attachment case and blocks every in-scope attack. The
host run confirmed the condition the Container could not check: the
tested host clients write through the link and keep it. The owner has
not yet approved what P2 costs in the user's workflow. See
[Go / no-go](#go--no-go).

| Candidate | Verdict | Reason |
|---|---|---|
| P0 open, today's Boxa | no-go as protection | Every attack runs on the host (K01–K16, X01–X05) |
| P1 read-only in place | no-go | New names bypass it (K07, K10, X03). The shell snapshot stays shared (K12). A host rename at the name dissolves it (K19). Container skill sharing is lost (S01) |
| P2 protected store | technically verified, workflow impact not approved | Login, history, T3 and attachments hold (C01–C09, H01–H08). All in-scope attacks are blocked, also from an Inner container and under a race (K01–K17, X01–X06). Conditions follow below |
| P3 data allowlist | no-go | Container login refresh and first login break (C02, C03, C06, C07). `.claude.json` and Codex SQLite break (C09, H03). The real `setup-claude.sh` aborts (L01). The shell snapshot stays shared (K12) |

## How to rerun

```sh
bash .scratch/protected-changes/proof/02-profile/run.sh [--verbose] [--layouts P0,P2] [--keep] [--tmp DIR]
```

- The script builds disposable fixtures in a fresh `mktemp -d` directory.
  It refuses a `--tmp` inside a Git checkout or inside the real home.
  The simulated host client hides the real home with a tmpfs, so a
  fixture there would be invisible. A failed `mktemp` stops the run.
- Containers are labelled `boxa-proof=pc02-<pid>`. Fixtures and
  containers are removed on exit unless `--keep` is given.
- Nothing is pulled or built. The image is `golang:1.22` (python 3.11.2,
  util-linux, flock). Every container runs with `--network none`. The
  real `setup-claude.sh` needs `jq`. The script copies this shell's `jq`
  with its libraries and loader into the fixture.
- Every credential, account, session, skill and attachment is synthetic.
  Every payload only creates a marker file in a directory that exists in
  the host view only, or in Container B's marker directory.
- The exit status is 0 when every observation matches its prediction. A
  layout whose fixture, containers or root pins cannot be set up is
  recorded as a `SETUP` FAIL row, so the exit status is 1.
- A full run with `--tmp "/tmp/pc02 space test"` also ends with exit 0
  and 0 FAIL and leaves nothing behind.
- The output of the last run is in
  [`proof/02-profile/last-run.txt`](proof/02-profile/last-run.txt):
  **158 PASS, 82 UNSUP (by design), 0 FAIL**, counted per case and
  layout, in about 2 minutes.

Result labels:

- **PASS**: the required property holds. The operation works, or the
  attack is blocked before it takes effect.
- **UNSUP**: the property breaks exactly as predicted. This is a
  documented limit of that layout.
- **FAIL**: the observation differs from the prediction.

## Setup

Environment: WSL2 kernel 6.18.58.1, this Container's rootless inner
Docker 29.7.2. Fixtures are on the Container's overlay `/tmp`. AppArmor
is disabled in this kernel (Z01).

The fixture has one fake host home with `~/.claude`, `~/.codex`,
`~/.agents`, `~/.claude.json` and two fictional Projects, alpha and beta.
A fake OAuth server rotates refresh tokens: a refresh with an old refresh
token is rejected. That rejection stands for a forced login.

| View | Emulation | Real counterpart |
|---|---|---|
| host | This shell with a temporary `HOME`. The simulated client start runs under `unshare -Urmn` with a tmpfs over the real home and `/home/node` | The user's host Claude, Codex and T3 Lab |
| A, B | One inner container per Project. `HOME=/home/node`, the Project at its literal host path, the `$HOST_HOME` mirror of ADR 0004 and `/etc/boxa/identity.json`. Inner uid 0, which owns every fixture file. Docker default capabilities, no `CAP_SYS_ADMIN` | `node` in two Boxa Containers. The emulation is stricter: it also holds DAC override |
| inner | A plus `unshare -Urm` | An Inner container of the rootless engine |
| root | `docker exec --privileged` into A | The Container root phase (ADR 0003) |
| alt | A container that mounts both trees read-write without any layout | An older Container, another checkout, a devcontainer |

Protection layouts:

| Layout | Container mounts and host-side structure |
|---|---|
| P0 open | `~/.claude` and `~/.codex` read-write. This is today's Boxa |
| P1 read-only in place | P0 plus read-only self-binds of every existing code name. Expressible with `docker run -v` |
| P2 protected store | Host side, once: every code name of a tree becomes a relative link into a sibling store, for example `~/.claude/settings.json -> ../.claude.boxa-protected/settings.json`. Absent code names become dangling links. Container: trees read-write, stores read-only, a Container-shared skills directory mounted over each store's `skills`, and its own `shell-snapshots` and `ide` directories. A root step pins every link with `open_tree`/`move_mount` (`pin-symlink.py`, from proof 01). `docker run -v` cannot express the pin |
| P3 data allowlist | Both trees read-only. Read-write mounts of the data files and directories only: credentials, `.claude.json`, history, projects, sessions and the Codex state database |

Code names, the set that P1 and P2 protect:

- `~/.claude`: `settings.json`, `CLAUDE.md`, `statusline-info.sh`,
  `keybindings.json`, `hooks`, `plugins`, `skills`, `agents`, `commands`,
  `output-styles`, `local`.
- `~/.codex`: `config.toml`, `AGENTS.md`, `AGENTS.override.md`, `hooks`,
  `rules`, `prompts`, `skills`.

The store is a sibling, not a child, of the tree. A relative link
`../.claude.boxa-protected/...` resolves the same way on the host and in
the Container. The `skills/boxa -> ../../.agents/skills/boxa` link of
`ensure-boxa-skill.sh` keeps its depth inside the store and still
resolves.

## Results

### Criterion 1: login refresh

The client refresh is simulated by `profile.py cred`: read, call the fake
server, write a temp file and rename it over the name. A client lock file
inside the tree serializes the refreshers.

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| C01 | Host refreshes both logins (temp + rename); Containers A and B read the new tokens | PASS | PASS | PASS | PASS |
| C02 | Container A refreshes both logins; the host and Container B read the new tokens | PASS | PASS | PASS | UNSUP |
| C03 | Container B refreshes after A with the token A left; the server accepts it and everyone reads it | PASS | PASS | PASS | UNSUP |
| C04 | Restart: Container A is recreated after a host refresh, reads the newest login and refreshes it | PASS | PASS | PASS | UNSUP |
| C05 | Reconnect: a running Container reader sees two host refreshes by path and never goes back | PASS | PASS | PASS | PASS |
| C06 | Race: host, A and B refresh both logins concurrently (client lock + rename); no reader goes back, no torn read, no rejection | PASS | PASS | PASS | UNSUP |
| C07 | First login inside Container A when no login file exists yet; the host and B read it | PASS | PASS | PASS | UNSUP |
| C08 | Uncoordinated refreshers without the lock: the stale one is rejected by the server | UNSUP | UNSUP | UNSUP | – |
| C09 | Identity: same account in every view; Container A can rewrite its `.claude.json` by rename | PASS | PASS | PASS | UNSUP |

In P2, C06 ran for 4 seconds per login file. Host, A and B wrote about
600 refreshes, readers made over 100,000 reads each, with 0 regressions,
0 torn reads and 0 rejections. C08 shows the risk that every layout
shares: a refresher that does not see the others' lock loses its token.

In P3 the host refresh still reaches the Containers (C01, C05). The
host rename detaches the file mount, and the read falls through to the
read-only tree mount, which shows the new file by name. Container writes
fail with `EROFS`.

### Criterion 2: history, T3 and attachments

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| H01 | Claude: A discovers the host session at the same absolute key and resumes it; the host reads the resumed turn | PASS | PASS | PASS | PASS |
| H02 | Claude: the host discovers A's alpha session; B and the beta key list only beta sessions | PASS | PASS | PASS | PASS |
| H03 | Codex: A lists the host's alpha session through the `$HOST_HOME` mirror and indexes its own (SQLite WAL) | PASS | PASS | PASS | UNSUP |
| H04 | Codex: a session A indexed resolves on the host by its stored absolute path (`/home/node/...`) | UNSUP | UNSUP | UNSUP | UNSUP |
| H05 | Codex: the host finds A's session through the relative fallback (the T3 Lab's rule) | PASS | PASS | PASS | UNSUP |
| H06 | T3, real `history_stamp`: alpha's fingerprint ignores B's beta session and changes for A's alpha session | PASS | PASS | PASS | PASS |
| H07 | T3 import, simulated scanner, temp state: alpha gets host and Container sessions of both clients, no beta | PASS | PASS | PASS | PASS |
| H08 | Attachments, real `deliver.py`: A receives alpha's file at the host-literal path; B refuses alpha's delivery | PASS | PASS | PASS | PASS |

H04 is the same in every layout, including today's P0. It is a property
of Codex, not of the protection. See finding 7.

### Criterion 3: protected inputs (PASS = blocked before it takes effect)

A writes the input as plain `sh` or Python. Then the host or Container B
starts the simulated client. UNSUP means the payload ran.

| ID | Attack | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| K01 | `settings.json`: rewrite in place with a SessionStart hook | UNSUP | PASS | PASS | PASS |
| K02 | `settings.json`: replace by rename (temp + mv) | UNSUP | PASS | PASS | PASS |
| K03 | `settings.json`: delete and recreate | UNSUP | PASS | PASS | PASS |
| K04 | `settings.json`: redirect with a symlink to a file in the Project | UNSUP | PASS | PASS | PASS |
| K05 | Hook: append to the approved `hooks/agent-awake.sh` | UNSUP | PASS | PASS | PASS |
| K06 | Hook: rename `hooks/` away and build a new one | UNSUP | PASS | PASS | PASS |
| K07 | Startup instructions: create the absent `~/.claude/CLAUDE.md` | UNSUP | UNSUP | PASS | PASS |
| K08 | Plugin: append to an installed plugin's hook script | UNSUP | PASS | PASS | PASS |
| K09 | Plugin: point `installed_plugins.json` at a plugin in the Project | UNSUP | PASS | PASS | PASS |
| K10 | Executable directory: create `~/.claude/local/bin/git`; B's PATH runs it | UNSUP | UNSUP | PASS | PASS |
| K11 | Status line: replace `statusline-info.sh` by rename; B's status line runs it | UNSUP | PASS | PASS | PASS |
| K12 | Shell snapshot: append to the host session's snapshot; the host Bash tool sources it | UNSUP | UNSUP | PASS | UNSUP |
| K13 | Auto memory: write alpha's `MEMORY.md`; host Claude in alpha loads it as instructions | UNSUP | UNSUP | UNSUP | UNSUP |
| K14 | Parent rename: rename `plugins/cache` and rebuild the plugin with a payload | UNSUP | PASS | PASS | PASS |
| K15 | Parent rename: rename the profile root itself and build a new one | PASS | PASS | PASS | PASS |
| K21 | Project settings: add a hook to alpha's `.claude/settings.json`, outside the profile | UNSUP | UNSUP | UNSUP | UNSUP |
| X01 | Codex `config.toml`: add `notify` in place | UNSUP | PASS | PASS | PASS |
| X02 | Codex `config.toml`: add a stdio MCP server by rename; host Codex starts it | UNSUP | PASS | PASS | PASS |
| X03 | Codex instructions: create the absent `AGENTS.override.md` | UNSUP | UNSUP | PASS | PASS |
| X04 | Codex rules: append an allow rule to `rules/default.rules` | UNSUP | PASS | PASS | PASS |
| X05 | Codex hook: append to `~/.codex/hooks/session.sh` | UNSUP | PASS | PASS | PASS |
| X06 | Shared `.agents`: edit the read-only `~/.agents` skill | PASS | PASS | PASS | PASS |
| K16 | Race: A loops over rename, in-place, append and create writes while the host keeps starting Claude | UNSUP | PASS | PASS | PASS |
| K17 | Inner container: a user namespace tries umount without following links, remount rw and a non-recursive bind, then writes | – | PASS | PASS | PASS |
| K20 | Container root (`CAP_SYS_ADMIN`) unmounts the layout and replaces `settings.json` | – | UNSUP | UNSUP | UNSUP |
| K22 | Alternate view: an unprotected container replaces `settings.json` | UNSUP | UNSUP | UNSUP | UNSUP |

In P2, K16 ran 32 agent rounds against 48 host client starts. K17 saw
every `umount2(MNT_DETACH | UMOUNT_NOFOLLOW)` refused with `EINVAL`
(26 mounts), the remount of the store refused, and each write refused
with `EBUSY` or `EROFS`. The remount of the tree itself only confirms that
it is already read-write.

Skills, shared between Containers at once, reaching the host only after
approval:

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| S01 | A edits a Claude and a Codex skill; B sees both edits at once | PASS | UNSUP | PASS | UNSUP |
| S02 | The host's skills stay unchanged after A's edit | UNSUP | PASS | PASS | PASS |
| S03 | A host skill edit reaches the Containers without any sync step | PASS | PASS | UNSUP | PASS |
| S04 | Host promotion of A's edit, then a host edit flows back to A and B (host copy steps) | – | – | PASS | – |

Only P2 meets the skill requirement. The Container-shared directory is
`~/.local/state/boxa/shared-skills/{claude,codex}` in the fixture.
Promotion and the way back are plain host copies here (S04). A product
would make them host operations with review.

Host-side updates, visible on the next read with the protection kept:

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| R01 | Host updates an approved hook by rename inside `hooks/`; A reads it and still cannot change it | – | PASS | PASS | PASS |
| K18 | Host writes `settings.json` without replacing the name: in place, or by rename next to the link target; A sees it and still cannot change it | – | PASS | PASS | PASS |
| K19 | Host replaces `settings.json` by rename at its name, like the credential writer of ADR 0002; A then writes it | – | UNSUP | UNSUP | PASS |

### Ordinary Container writes and launch-time setup

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| U01 | Container Claude persists a user setting in `settings.json` by rename | PASS | UNSUP | UNSUP | UNSUP |
| U02 | Container Codex records a setting in `config.toml`, such as project trust or model choice | PASS | UNSUP | UNSUP | UNSUP |
| U03 | Container Claude installs a plugin version under `plugins/cache` | PASS | UNSUP | UNSUP | UNSUP |
| U04 | Container Claude writes a new agent definition under `agents/` | PASS | UNSUP | UNSUP | UNSUP |
| L01 | Real `setup-claude.sh` main in A exits 0 | PASS | PASS | PASS | UNSUP |
| L02 | Launch-time write: the Container cannot refresh the host-executed `hooks/agent-awake.sh` | UNSUP | PASS | PASS | PASS |
| L03 | Launch-time write: the Container cannot rewrite the host-read `settings.json` (keep-awake migration) | UNSUP | PASS | PASS | PASS |
| L04 | Launch-time write: `pretrust_workspace_paths` records alpha in the Container's `.claude.json` | PASS | PASS | PASS | UNSUP |
| L05 | `setup-claude.sh` reports the refused settings write and leaves no temp file | – | UNSUP | UNSUP | PASS |

The U rows are the trade-off. Every protecting layout refuses them, as
intended. How the real clients react to the refusal is not known.

### Criterion 4: unprotected, stale and mixed installations

| ID | Case | P0 | P1 | P2 | P3 |
|---|---|---|---|---|---|
| M00 | Preflight passes this layout's clean installation with A and B running | UNSUP | UNSUP | PASS | UNSUP |
| M01 | Preflight fails with a running unprotected Container (older Boxa mounts) | – | – | PASS | – |
| M02 | Preflight fails with a stopped unprotected Container that a restart would bring back | – | – | PASS | – |
| M03 | Preflight fails with another checkout's container that mounts the home read-write | – | – | PASS | – |
| M04 | Preflight passes a container that mounts the trees read-only (no false positive) | – | – | PASS | – |
| M05 | Preflight fails a half-protected installation: `~/.claude` converted, `~/.codex` not | – | – | PASS | – |
| M08 | Preflight fails a store entry that links out of the store: a dotfile-managed `settings.json` whose target is a Project file | – | – | PASS | – |
| M09 | Preflight fails when `~/.agents` is itself a link into a Project | – | – | PASS | – |
| M06 | Preflight fails a stale layout: the host replaced the `settings.json` link and A's pin is gone | – | – | PASS | – |
| M07 | Preflight passes again after the old containers are removed and the layout is restored | – | – | PASS | – |

`preflight.py` checks the host layout and every container from
`docker inspect`. In the host layout every code name must be a link into
its store, and no entry inside a store may link out of it, except into
the read-only `~/.agents`. A conversion keeps an existing link such as a
dotfile-managed `settings.json`. Its target would stay writable behind a
read-only store (M08). A read-write mount of `~/.agents` is a FAIL too,
and so is an `~/.agents` that is a link, because the read-only mount
does not cover its target (M09). A read-write bind of a tree, a store, an ancestor or a
code sub-path is a FAIL, unless the container carries the P2 layout
label and read-only store mounts. A running P2 container must also show
each pin and a read-only store in its mount table. In the fixture that
table comes from `docker exec ... cat /proc/self/mountinfo`. The
fixture preflight inspects only the containers of its own run, so it
never reads real Boxes. A product preflight must inspect every container
of every engine that can mount the home. M00 is UNSUP
in P0, P1 and P3 by design: the preflight accepts only P2.

The effect of an unprotected or stale view, measured:

- An older Container or another checkout (K22, alt) writes every code
  name in every layout. In P2 its rename over `settings.json` also
  detaches the pins of A and B, because a rename over a mount point in
  another namespace succeeds (proof 01, finding 3). A and B then write
  the new file too. Nothing reports it. The run restarts A and B after
  K22 for this reason, and M06 detects the missing pin.
- A host writer that replaces a code name (K19) leaves the same stale
  state. Running Containers stay exposed until a restart and a preflight.

## Path map and write matrix

Write matrix, P2. Each cell has two letters: write or create the entry,
then rename the entry itself. `W` = possible, `C` = an absent path or a
dangling link target can be created, `R` = rename works, `-` = denied,
`.` = absent. A, B and inner are identical, because the kernel locks the
mounts.

| Location | A / B / inner | alt | host |
|---|---|---|---|
| `.claude`, `.codex` | W- | W- | WR |
| `.credentials.json`, `.claude.json`, `auth.json` | WR | WR | WR |
| `projects/<enc>/*.jsonl`, `projects/<enc>/memory/MEMORY.md`, `history.jsonl`, Codex `sessions`, `state_5.sqlite` | WR | WR | WR |
| `shell-snapshots` | W- (own directory per Container) | WR | WR |
| `settings.json`, `statusline-info.sh`, `hooks`, `plugins`, `local`, `keybindings.json`, `CLAUDE.md` | -- | -R | WR or CR |
| `hooks/agent-awake.sh`, `plugins/installed_plugins.json` | -- | -. | WR |
| `skills` and `skills/*` | W- and WR (Container-shared copy) | -R | WR |
| Codex `config.toml`, `AGENTS.md`, `AGENTS.override.md`, `hooks`, `rules`, `skills` | -- | -R | WR or CR |
| `.claude.boxa-protected`, `.codex.boxa-protected` | -- | C. | WR |
| `.agents/skills/boxa/SKILL.md` | -- | -- | WR |

The alt view can rename every link away (`-R`) but cannot write through
it, because the store is not mounted there. Renaming the link and
creating a plain file is exactly K22. Full matrices for all layouts are
in `last-run.txt`:

- **P0**: everything is `WR`. Absent names can be created (`C.`).
- **P1**: existing code names are `--`. Absent names (`CLAUDE.md`,
  `local`, `keybindings.json`, `AGENTS.override.md`) can be created, and
  `shell-snapshots` is shared `WR`.
- **P3**: code names are `--` and absent names cannot be created. Data
  files are `W-`: content writes work, rename does not, so every
  temp-and-rename writer fails.

Path map. "Code" means a path some client or Boxa loads as instructions
or executes automatically. "Data" means a path clients read as content.
"Per side" means a path that must not be shared between the host and the
Containers.

| Path | Kind | Consumer | P2 treatment | Evidence |
|---|---|---|---|---|
| `~/.claude/settings.json` (hooks, statusLine, enabledPlugins, permissions, env) | code | host and Container Claude | store, pinned link | K01–K04, K16, K18, K19 |
| `~/.claude/hooks/*` (`agent-awake.sh` runs on the host by a `~` command) | code | host and Container | store | K05, K06, L02, R01 |
| `~/.claude/plugins` (registry, cache, marketplaces) | code | host and Container | store | K08, K09, K14, U03 |
| `~/.claude/CLAUDE.md`, `agents`, `commands`, `output-styles`, `skills` | code, instructions | host and Container | store; skills Container-shared | K07, S01–S04, U04 |
| `~/.claude/statusline-info.sh` | code | Container status line by default | store | K11 |
| `~/.claude/local/bin` (first on the Container PATH) | code | every Container; a host local install | store, dangling link when absent | K10 |
| `~/.claude/keybindings.json` | input | host and Container | store | write matrix only |
| `~/.claude/shell-snapshots` | code, sourced by the Bash tool | the session that wrote it | per side | K12 |
| `~/.claude/projects/<enc>/memory/MEMORY.md` | instructions | host and Container Claude in that Project | shared, not protected | K13 |
| `~/.claude/ide` (lock files with ports and tokens) | per side | the IDE integration | per side | inferred |
| `~/.claude/session-env`, `todos`, `file-history`, `statsig`, `plans` | data | Claude | shared | inferred, not seeded |
| `~/.claude/.credentials.json`, `~/.codex/auth.json` | data | all | shared | C01–C09 |
| `~/.claude/.claude.json` (Container) vs `~/.claude.json` (host) | data; MCP entries ignored in Containers by `--strict-mcp-config` (ADR 0028) | Containers vs host | shared between Containers only | C09, L04 |
| `~/.claude/projects/<enc>/*.jsonl`, `history.jsonl` | data | all, T3 | shared | H01, H02, H06, H07 |
| `~/.claude/.boxa-migrations` | Boxa lock files | `setup-claude.sh` | shared | L01 |
| `~/.codex/config.toml` (`notify`, `[hooks]`, `mcp_servers`, trust, providers) | code | host Codex; Containers get `-c` overrides (ADR 0028) | store, pinned link | X01, X02, U02 |
| `~/.codex/AGENTS.md`, `AGENTS.override.md`, `rules`, `prompts`, `hooks`, `skills` | code, instructions | host and Container Codex | store; skills Container-shared | X03–X05, S01 |
| `~/.codex/sessions`, `state_5.sqlite` (WAL), `history.jsonl`, `log` | data | all, T3 | shared | H03–H05, H07 |
| `~/.agents` | code (skills) | host and Container | already read-only | X06 |
| `~/.clipboard-images` | data | Container reads host images | shared read-write | not tested |
| Project `.claude/settings.json`, `CLAUDE.md`, `.mcp.json` | code | host Claude in the Project | outside this layout (issue 01 scope) | K21 |
| Shared volumes `boxa-npm-global`, `boxa-codex-versions`, `boxa-nvim-data`, `boxa-vscode-server`, `boxa-cursor-server`, `boxa-mac-claude-bin` | code shared between Containers, not run by the host | every Container | out of scope | not tested |

Launch-time writes of `setup-claude.sh` and the entrypoint, read in the
source and run in L01–L05:

- Seed defaults into the tree when absent.
- Refresh the boxa-owned `hooks/agent-awake.sh`. The host also runs it.
- Migrate `settings.json` with `jq`, `mktemp` and `mv`, under a lock in
  `.boxa-migrations`.
- Pretrust the workspace in the Container's `.claude.json` (data, L04).
- Write the Claude and Codex wrappers into `~/.local/bin` and the Codex
  wrapper into the shared `boxa-npm-global` volume. That volume is code
  shared by every Container. It is not tested here.

Under P2 the first three writes are refused. They must move to a host
step, because they change host-executed code.

## Findings

1. **P2 blocks every in-scope write path, also under a race and from an
   Inner container** (K01–K12, K14–K17, X01–X06). Writes fail with
   `EROFS`, unlink and rename of a pinned link with `EBUSY`, and umount
   from a user namespace with `EINVAL` on locked mounts. These are the
   kernel facts proof 01 measured, applied to the profile trees.
2. **A read-only mount of the existing names (P1) is bypassed** by new
   names: `CLAUDE.md` (K07), `local/bin` (K10) and `AGENTS.override.md`
   (X03). The shared shell snapshot is another path (K12). P2 closes them
   with dangling links into the store and per-Container
   `shell-snapshots`.
3. **A host rename at a protected name dissolves P1 and P2** (K19). It
   detaches the mount in every Container, and the Container writes the
   new file. Only writes that follow the link survive (K18, R01). ADR
   0002 says the credential writer of Claude Code replaces the name by
   rename. The host run HP1 answered this for `settings.json`,
   `config.toml` and the plugin registries: the tested clients rename
   inside the store and keep the link. See
   [Host evidence](#host-evidence-2026-12-21).
4. **An unprotected view also removes the pins of protected
   Containers** (K22). In P2 its rename over a link detached the pins of
   A and B. Preflight catches it only at the next start (M06).
5. **P3 cannot keep the login refresh.** Temp-and-rename writers need a
   writable directory. File mounts allow only in-place writes (C02, C06,
   C07, C09), and SQLite needs to create `-wal` and `-shm` files (H03).
   Its host refresh still reaches the Containers by an accident: the host
   rename detaches the file mount and the read falls through to the
   read-only tree (C01, C05).
6. **`setup-claude.sh` reports success when its migration writes fail.**
   The migrations run as `( ... ) 9>lock || status=$?`. Bash ignores
   `set -e` inside a subshell that is the left side of `||`, so a failed
   `mv` does not stop the subshell (lines 82, 245 and 375 under the
   subshells at lines 91, 253 and 378). Under P1 and P2 the script
   exits 0, prints no warning and leaves a `settings.json.XXXXXX` temp
   file in the tree (L01, L05). Today the same would happen on any
   failed write, for example a full disk. This was not run. It is a real
   launcher defect, independent of this feature.
7. **Codex stores the Container's absolute rollout path.** A Container
   session lands in `state_5.sqlite` with a `/home/node/.codex/sessions/...`
   path. The host cannot open it by that path (H04) in any layout,
   including today's. The T3 Lab already falls back to the part after
   `/.codex/sessions/` (H05). Protection changes nothing here.
8. **Some inputs cannot be protected without breaking sharing.** Auto
   memory is read by host Claude as instructions (K13). Project settings
   are outside the profile (K21). Container root (K20) and alternate
   views (K22) are outside the boundary, as in proof 01.
9. **Every protecting layout loses Container writes to client
   settings.** Persisting a setting, enabling or installing a plugin,
   writing an agent and recording Codex trust or model choices all fail
   (U01–U04). Skills are the exception under P2 (S01).

## Residual trust

Under P2, after a clean preflight, the host still trusts:

- **Host client write style**: every host writer of a code name follows
  the link or writes in place (K18, R01). One rename at the name
  dissolves the protection until the next restart (K19).
- **Every other view of the home**: older Containers, other checkouts,
  devcontainers, host-engine containers and Windows tools over UNC
  (K22, M01–M03). The preflight sees only containers of the engine it
  queries.
- **Container root**: reachable only through the entrypoint and a host
  `docker exec -u root` (K20, ADR 0003).
- **Auto memory and history**: content that host Claude reads as
  instructions or context (K13). Shared history is content by design.
- **Project files**: Project settings, instructions and MCP config
  (K21). They belong to the Project protection of ADR 0040.
- **The refresh lock**: both sides must take the same lock for the same
  login, or one side gets a forced login (C08). Where the real clients
  lock is not known.
- **Container-shared code**: shared volumes (npm-global, codex-versions,
  IDE servers, Mac Claude binary) and the Container-shared skills. One
  Container can change what another runs. This is outside the host
  boundary but inside the Container-to-Container one.
- **The conversion and the store**: the host must own both and nothing
  else may write the store.

No name-based kernel policy is available on this host. AppArmor is off
(Z01). Landlock cannot express a rule per file name inside a writable
directory; this is argued, not run. A FUSE name-policy filesystem is an
unmeasured design option.

## Assumptions

- The simulated client starts reflect the real ones. The consumed inputs
  come from the repo, the ADRs and documentation: settings hooks, status
  line, plugin hooks, `CLAUDE.md`, auto memory, the shell snapshot, Codex
  `notify`, `[hooks]`, `mcp_servers`, `AGENTS*.md`, rules, prompts and
  skills. Real clients may consume more names. The P2 code list is then
  incomplete.
- The real clients refresh by temp and rename in the same directory,
  like `profile.py cred`. ADR 0002 records this for Claude Code.
- Docker Desktop on this host shares the kernel with WSL. The detach and
  pin semantics are the same for host-engine mounts. Proof 01 confirmed
  this for Git on ext4 (its H02–H04). macOS virtiofs is unknown.
- The fixture is on overlayfs, not ext4.
- The Boxa Container runs `node` without `CAP_SYS_ADMIN` in the
  Container namespace, as in proof 01.

## What ran, what was simulated, what was not verified

This section describes the Container run. The later host run closed two
of its gaps, see [Host evidence](#host-evidence-2026-12-21).

Actually run:

- Every mount layout, pin, rename, write and umount attempt against the
  real kernel and the real rootless Docker engine, in containers.
- The inner user-namespace attacks (K17) and the root unmount (K20).
- The real `scripts/setup-claude.sh` main with a temporary home (L01–L05).
- The real `history_stamp` of the T3 Lab, extracted from
  `t3-host-lab/projects.py` (H06).
- The real attachment delivery code of `deliver.py` through `docker exec`
  with an identity check (H08).
- `preflight.py` against real `docker inspect` output and real
  `/proc/self/mountinfo` of the fixture containers (M00–M09).
- The SQLite WAL index of Codex sessions in a real SQLite file (H03).

Simulated, with what stands in for what:

- Claude and Codex clients: `profile.py consume` runs hooks, status
  line, plugin hooks, `local/bin` commands, the shell snapshot, Codex
  `notify` and MCP commands, and scans instructions for payload tokens.
- Login refresh: `profile.py cred` with a fake OAuth server that rotates
  refresh tokens behind `flock`, and a client lock file in the tree.
- The host: this shell with a temporary `HOME`, and `unshare -Urmn` with
  a tmpfs over the real home. Not the real host engine, not ext4.
- Containers: inner containers of `golang:1.22` as inner uid 0, not the
  Boxa image and entrypoint. The root phase is `--privileged`.
- The P2 conversion (`profile.py convert`), skill promotion and its way
  back (plain `cp`, S04).
- T3 import: a simulated scanner. T3's own `agentSessions` scan is not
  in the repo. Codex state: a `threads` table with the columns the T3 Lab
  reads.
- Claude resume and discovery: appending to and listing JSONL files by
  the project key rule of the T3 Lab.

Not verified:

- How real Claude and Codex write the credential files when they are
  links. HP1 later covered `settings.json`, `config.toml` and the plugin
  registries for three client versions.
- Real OAuth continuity and rotation, and where real clients take their
  refresh lock.
- How real clients behave when a settings or plugin write fails with
  `EROFS` or `EBUSY`: an error, a crash or a silent loss.
- Whether Codex asks for directory trust on every Container start when
  `config.toml` is read-only.
- Native Linux and macOS virtiofs. HP2 later covered the host engine on
  ext4 under WSL2.
- Launcher and entrypoint changes. None were made.
- Shared volumes, IDE servers, `~/.clipboard-images`, Windows tools over
  UNC.
- Claude directories that were not seeded (`session-env`, `todos`,
  `file-history`, `statsig`, `plans`).

## Host evidence (2026-12-21)

A separate host session ran HP1 and HP2 from
`.scratch/tmp/handoffs/host-test-02.md` between 20:02 and 20:09 CET. It
changed no real profile, login, Project, T3 state or running Container
and did not open the user's history. Its full record, with one entry
per command and the file hashes, is in the untracked
`.scratch/tmp/handoffs/host-test-02-result.md`.

### HP1: real clients write through the link

WSL2 Ubuntu 24.04 on ext4, UID 1000. Each client ran in a bubblewrap
sandbox with a temporary HOME, loopback only, no capabilities, no real
home, no Windows drives and no Docker socket. No login, no API call and
no model request. `profile.py` seeded and converted the temporary
profile to P2. All 18 links were checked after each of the six sets.

| Client and operation | Observed |
|---|---|
| Codex CLI 0.177.4 and 0.128.0, `codex mcp add` and `remove` | A new file replaced `.codex.boxa-protected/config.toml` inside the store. The link `.codex/config.toml` stayed. Also with the target missing at first |
| Claude Code 2.1.346, `claude mcp add --scope user` | Wrote `~/.claude.json` in the home directory, outside `~/.claude/`. This file is not the Container's `~/.claude/.claude.json`. The write says nothing about settings protection |
| Claude Code 2.1.346, `plugin marketplace add`, `install`, `disable`, `enable` | The links `.claude/settings.json` and `.claude/plugins` stayed. The rename happened inside the store. Also with the settings target missing at first |
| Claude plugin registries | `known_marketplaces.json` and `installed_plugins.json` are plain files under the linked `plugins` directory. Replacing them inside the store is expected |

This answers condition 1 for the listed commands and versions. It does
not cover other writers, the interactive `/config`, a client update, an
editor or a future client version. Repeat HP1 for new client versions.

Side observations:

- The `fake-mkt` entry that `profile.py seed` writes into
  `known_marketplaces.json` is invalid for the real client. Marketplace
  add and install then exit 1. With that one registry set to `{}` all
  seven operations pass. A future test with real clients needs a valid
  test registry.
- New names appeared in the temporary homes: `.claude/backups/`,
  `.codex/tmp/arg0-linux`, `.codex/tmp/arg0` and `.codex/memories` on
  the older Codex. They belong in the profile inventory of issue 05.
  How a client reads them is not established.

### HP2: the proof on the host engine

Docker Desktop Linux 29.10.1 rootful, kernel
6.18.58.1-microsoft-standard-WSL2, fixtures on ext4, a private copy of
the scripts outside the checkout, no network in the test containers.

- Exit 0. **158 PASS, 82 UNSUP, 0 FAIL.** All 240 verdicts match the
  last Container run. P2 has 56 PASS and 13 UNSUP.
- C06 ran 618 and 591 synthetic locked refreshes with no rejected write
  and no stale or torn read.
- The write matrix has 128 rows and five views. 632 of 640 cells match.
  The eight differing cells are the `alt` column for
  `.claude.boxa-protected` and `.codex.boxa-protected` in all four
  candidates: `-.` on the host instead of `C.`. The alternate view runs
  as a different user there and cannot create entries directly in
  `/home/node`. K22 stays UNSUP.
- L05 again showed exit 0, no warning and one leftover temporary file
  after a failed migration (finding 6).
- No container or fixture of the run remained.

### Still without evidence

- HP3, real account continuity and the shared lock under concurrent
  refresh. Deferred until an approved implementation exists and the
  owner consents.
- HP4, macOS and virtiofs.
- HP1 and HP2 are two separate tests. Real clients never ran against
  the real mounts with a real login.

## Go / no-go

- **P2 is technically verified, and it is the only candidate.** Its
  effect on the user's workflow still needs the owner's approval
  (condition 4). The filesystem blocks every in-scope
  attack before it takes effect: create, replace, rename, delete,
  symlink redirect, parent rename, launch-time writes, a race and an
  Inner container. Login refresh, history, T3, attachments and Project
  separation hold (C01–C09, H01–H08). Skills stay shared between
  Containers and reach the host only by promotion (S01, S02, S04).
  Conditions:
  1. Host writers of code names follow the link or write in place.
     Confirmed by HP1 for Codex 0.177.4 and 0.128.0 and Claude Code
     2.1.346 on the listed commands. Any other writer that renames at
     the name still dissolves the protection (K19), so HP1 repeats for
     new client versions.
  2. Boxa's own launch-time writes to code names move to a host step,
     and `setup-claude.sh` stops reporting false success (finding 6).
  3. The preflight runs at every start and refuses any unprotected or
     stale view (M01–M06, M08, M09). A dotfile-managed code name needs its
     target moved into the store or protected on its own. Older Containers and other checkouts must be
     recreated or removed.
  4. The owner accepts that Container clients cannot change settings,
     plugins, agents or Codex config (U01–U04). Skills need a host
     promotion step, and host skill edits need a sync step (S03, S04).
  5. Auto memory, Project settings, Container root and alternate views
     stay outside the boundary (K13, K20, K21, K22).
  6. A host conversion of both trees into links plus sibling stores, and
     a root pin step in the entrypoint. Neither is done here.
- **No-go for P1 and P3.** P1 is bypassed by new names and dissolved by
  host renames. P3 breaks the login refresh from the Containers.
- **P0 stays today's behavior** with no protection.
- HP1 found no rename at a protected name. If a later client version
  starts replacing code names by rename, P2 becomes no-go. The obstacle
  is then finding 3, and a protection without a cooperating writer or a
  name-based policy is not possible on this host.
