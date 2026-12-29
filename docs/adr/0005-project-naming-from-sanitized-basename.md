# ADR 0005 — Project naming from sanitized basename

- **Status:** accepted
- **Date:** 2026-05-04
- **Builds on:** ADR 0004 (workspace mount no longer derives from project name)

## Context

Boxa derives several names from the project's path basename:

| Derived thing            | Format                                |
|--------------------------|---------------------------------------|
| Container name           | `boxa-<project>`                    |
| Hostname (`--hostname`)  | `<project>`                           |
| Per-project volumes      | `boxa-<project>-{history,docker}`   |
| Workspace alias symlink  | `/workspace/<project>`                |
| Traefik route host       | `[<port>.]<project>.<route-domain>`   |

The same conceptual `<project>` was previously computed inline at ~25 call
sites across `docker-run.sh`. Forward construction used the **raw basename**
(e.g. `Foo Bar` → `--hostname "Foo Bar"`, `-v boxa-Foo Bar-history:…`),
while reverse derivation (`${container#boxa-}`, the regex
`^boxa-.+-(history|docker)$`) implicitly assumed a **sanitized** form.

For an ASCII basename without spaces this matched by coincidence. For a
project at `~/Code/Foo Bar`:

- `docker run --hostname "Foo Bar"` → docker rejects, container fails to start.
- `-v boxa-Foo Bar-history:…` → docker mis-splits on the embedded space,
  produces a malformed mount, and `boxa reset/remove` later cannot find the
  resulting volume because its reverse-pattern expects the sanitized form
  (`Foo-Bar`).

This was a latent lifecycle bug — silent until a user happened to put a
project under a path with whitespace or diacritics. There was no module that
"owned" the project-naming concept; format changes (different prefix, a new
volume suffix, a different traefik domain) required coordinated edits in
three or more files.

## Decision

Introduce `lib/naming.sh` as the single source of truth for project naming.

**Sanitize end-to-end.** Hostname, volume names, and Traefik route host are
all built from the sanitized project name, matching the reverse-derivation
patterns. Forward and reverse become symmetric by construction.

**Public API:**

- `boxa::sanitize <s>` — `tr -cs 'a-zA-Z0-9_.-' '-'` followed by
  trim of leading/trailing dashes. Idempotent.
- `boxa::names_from_path <path>` — sanitizes the basename of a host
  filesystem path; exports the full set of `BOXA_*` derived names.
- `boxa::names_from_token <token>` — sanitizes a user-supplied token (e.g.
  `boxa foo bar`). Idempotent: the token form yields the same result as
  the path form for the same project.
- `boxa::volume_name <project> <suffix>` — builds `boxa-<p>-<s>`.
- `boxa::route_host <project> [port]` — builds the Traefik host with an
  optional port prefix.
- `boxa::project_volume_regex` — derived from
  `BOXA_PROJECT_VOLUME_SUFFIXES` so adding a suffix updates every reverse
  match site.

**Exported globals after `names_from_*`:** `BOXA_PROJECT_NAME`,
`BOXA_PROJECT_NAME_RAW`, `BOXA_CONTAINER_NAME`, `BOXA_HOSTNAME`,
`BOXA_VOL_HISTORY`, `BOXA_VOL_DOCKER`, `BOXA_WORKSPACE_ALIAS`. The
`BOXA_*` prefix avoids collision with bash's read-only `HOSTNAME`.

`BOXA_PROJECT_NAME_RAW` is exported (in addition to the sanitized name)
specifically to support the orphan-volume warning below.

**Out of scope:**

- The workspace **mount** (`-v $PROJECT_PATH:$PROJECT_PATH`) is a literal
  host path and is not derived from the project name (see ADR 0004).
  `WORKSPACE_DIR` is intentionally not part of this module.
- Container-side `setup-claude.sh` keeps its own one-line derivation
  (`/workspace/$BOXA_PROJECT_NAME`) from the env var. Sourcing
  `lib/naming.sh` inside the container would not pay back the cost.
- `apply_port_routes` as a whole stays in `docker-run.sh`; only the URL
  format goes through `boxa::route_host`. Traefik orchestration is a
  separate deepening candidate (`lib/traefik.sh`).

## Orphan volumes

The behavior change above is a **fix**, but on existing hosts there may be
volumes whose names use the old un-sanitized form (e.g.
`boxa-Foo Bar-history`). After sanitize-end-to-end, boxa no longer
references those volumes — and `boxa remove` cannot find them because
its reverse-derivation regex assumes the sanitized shape.

`docker-run.sh` therefore prints a one-line warning when
`BOXA_PROJECT_NAME_RAW != BOXA_PROJECT_NAME` **and** a legacy volume
exists, telling the user the exact `docker volume rm` command to run.

We deliberately do **not**:

- gate container start on the warning (the warning is informational),
- attempt automatic rename or copy (volumes can be large and the failure
  modes are unpleasant), or
- attempt to migrate data — the user owns this decision.

## Consequences

- Format changes to any derived name (different prefix, additional volume
  suffix, different route domain) edit one file.
- Whitespace/diacritics in project basenames now produce a working
  container and a discoverable volume set, rather than a docker rejection
  or a silent reverse-derivation miss.
- `tests/naming.sh` provides plain-bash coverage of the module without a
  test harness — adding a bats harness is intentionally deferred.
- Users with legacy un-sanitized volumes see a one-time warning; the data
  is not deleted automatically.

## Updates 2026-05-06 — tighten allowlist to RFC 1034/1035 LDH

The original sanitize accepted `[A-Za-z0-9_.-]`. Both `_` and `.` are valid
in docker container/volume names but **not** in DNS labels (RFC 1034/1035).
The same project name flows into the Traefik route host
`[<port>.]<project>.127.0.0.1.traefik.me`, where Django and other
RFC-strict frameworks reject hosts containing `_` with `DisallowedHost`.
A project at `~/Projekty/universe_media_api` produced exactly this:
the container started, but every browser hit died at the WSGI/ASGI host
check.

Tighten the allowlist to strict LDH (`[a-zA-Z0-9-]`). Same algorithm,
narrower set. `tr -s` collapse and edge-trim are unchanged; idempotency
holds.

**Active migration, not warn-only.** The original ADR took a deliberate
warn-only stance for un-sanitized volumes — "volumes can be large and the
failure modes are unpleasant." That policy assumed a user-driven cause
(rename the project directory, change basename). The LDH tightening is
different: it's a **break-fix** where every existing project with `_` or
`.` in its basename has been silently broken under Traefik routing.
Leaving those projects warn-only would force every user to manually
rename containers + copy volumes by hand.

`scripts/migrate-naming-ldh.sh` therefore actively migrated:

- per-project volumes are data-copied (`alpine cp -a`) into
  freshly-created LDH-named volumes, then the legacy volumes are
  removed. The migration **refuses** to migrate a volume whose LDH
  target already exists: two distinct legacy basenames can sanitize to
  the same LDH name (e.g. `foo_bar` and `foo.bar` both → `foo-bar`),
  and silent merge under `--auto` would mix unrelated projects' data.
  The user resolves manually with `docker volume rm <stale>` and
  `boxa migrate-naming`.
- the legacy container is stopped and removed (its `--hostname` is
  immutable post-`docker run`, so a rename would leave the un-LDH
  hostname inside; the next `boxa <project>` recreates the container
  cleanly against the migrated volumes)
- stale Traefik dynamic configs keyed by the legacy container name are
  deleted; `apply_port_routes()` regenerates them on the next start

`boxa update` ran the migration with `--auto`, mirroring the
`migrate-to-bindmount.sh` hook pattern (ADR 0002).

> **Pre-release cleanup:** the `migrate-naming-ldh.sh` migration, the
> `boxa migrate-naming` command, and the runtime legacy-container/volume
> warning were removed once every install had migrated. Fresh installs only
> ever produce LDH-clean names; the rationale is retained here as history.

## Amendment (2026-12-29): a stop refuses a converted name that fits two Containers

A typed name is converted like a folder name, so `boxa stop a_b` meant only the Project
`a-b`. With a Container `boxa-a_b` next to `boxa-a-b` it stopped `boxa-a-b`, and with
`--clean` it deleted the data of `a-b`, without a word about the Container that has
exactly the typed name.

Now `boxa stop <name>`, with and without `--clean`, asks Docker for both names in one
bounded question when the conversion changes the typed name:

| Containers, in any state | Result of `boxa stop a_b` |
| --- | --- |
| `boxa-a_b` and `boxa-a-b` | nothing is stopped or deleted, no picker, exit status 1. Both are named: the Project is stopped by its exact name, the other one through the picker of `boxa stop` |
| only `boxa-a-b` | it is stopped, as before |
| only `boxa-a_b`, or none | there is no Container of the Project: the picker or an error, as before |
| Docker gives no usable answer | nothing is stopped, exit status 1 |

Another similar name, for example `boxa-a.b`, does not count. It is not what was typed.

This supersedes, only for `boxa stop <name>`, the rule of `boxa::names_from_token` above
that the token form always yields the same result as the path form. It also supersedes
the sentence "A named stop still makes a Project from a folder name: `boxa stop a_b` is
`boxa-a-b`" in the ninth amendment of
[ADR 0035](0035-compose-aware-inner-shutdown.md) for the case that both exist. The
function itself, the names of new Projects, `boxa stop --all`, the picker, the emergency
stop, the verified stop of T3 Lab and `boxa remove` do not change.

Proven only with a fake `docker`, in `tests/stop-bounds.sh` and
`tests/test_stop_name_pty.py`.

## Second amendment (2026-12-29): a removal means one name or deletes nothing

`boxa remove <name>` asks for no confirmation. It treated the typed and the converted
name as one Project. `boxa remove a_b` without volumes `boxa-a_b-*` deleted the Project
`a-b` and never named a Container `boxa-a_b`. With such volumes it deleted them and also
the stopped Container, the registered path, the settings and the ssh-agent of `a-b`. A
failed volume question counted as "no such volume".

Now a name has signs when one of these exists for exactly that name: a Container in any
state, a volume with a suffix of `BOXA_PROJECT_VOLUME_SUFFIXES`, a row of
`projects.json`, a route file, an HTTPS file. When the conversion changes the typed name:

| Typed name has signs | Converted name has signs | Result of `boxa remove a_b` |
| --- | --- | --- |
| a Container, a volume or a file | only rows of `projects.json`, and the folder of every such row is named exactly like the typed name | one folder with old literal data: the typed name and those rows with their settings and ssh-agents, as before |
| yes | anything else | nothing is deleted, exit status 1, no picker. Both names are printed with their signs and a way to go on for each |
| yes | no | the typed name alone |
| no | yes or no | the Project with the converted name, as before |
| Docker did not answer | | nothing is deleted, exit status 1 |

- The first row is the only join that stays. Boxa registers a folder under the converted
  name of its real last component, so a row of `a-b` with the folder `a.b` is another
  Project, and a Container, volume or file of `a-b` is a second set of data. Two folders
  with the same last name share their data as always.
- The refusal advises only `boxa remove a-b`, which converts to itself, and the picker.
  Other messages about a converted name advise only the picker.
- The check runs again under the lock, which covers both names. A different result
  deletes nothing.
- An entry of the picker, also with "* Remove all", is exactly that name and is never
  converted. An entry of `projects.json` with characters that no volume or file of Boxa
  can have stands for its path and settings only.
- A path keeps its meaning: its name in `projects.json`, or else the converted name of the
  folder.
- No failed question to Docker counts as "not there", also not in the list and in the
  question before a deletion. The volumes are now listed before the Container is removed.

Agent-browser logs are no sign, because it can need `sudo` to list them. The picker does
not offer a name that has only a Container, a route or an HTTPS file. The refusal then
says so and lists what to look at.

This supersedes, only for `boxa remove <name>`, the rule of `boxa::names_from_token` above
that the token form always yields the same result as the path form. It also supersedes "and
`boxa remove` do not change" at the end of the amendment before this one, and the
sentence under "Orphan volumes" that `boxa remove` cannot find volumes with an
un-sanitized name, for names of `A-Za-z0-9_.-`. The function itself, the names of new
Projects and `boxa stop` do not change.

Proven only with a fake `docker`, in `tests/remove.sh` and `tests/test_remove_pty.py`.
