# Notes on installing the client (part B)

Raw facts for the final README. Prototype: `install.py` refuses to run outside
a disposable container. The archive and trust record are in [FORMAT.md](FORMAT.md).

## Commands

```sh
install.py --root LAB install --archive A --trust trust.json --server S --settings settings.json
install.py --root LAB check | rollback | status | binary
install.py server-digest OFFICIAL.tar.gz --sha256 SHA
```

`--help` describes every command and the four required settings. Exit 0 is
success, 1 a refusal with the reason on stderr and the pair still selected.
Example settings:

```json
{"picker": "http://127.0.0.1:39831", "boxaRuntimeMode": "full-access",
 "hostComposerMode": "approval-required", "claudeContextDisplayLimit": 400000}
```

What a container needs before the first command: a normal user, Python 3.11,
the marker file `/etc/t3-client-delivery-disposable` made by root, and a Lab
directory on the container's own file system (no mount). `LAB` may be
`$HOME/.local/state/boxa/t3-host-lab` of that container.

To start the selected server: `"$(install.py --root LAB binary)" --base-dir LAB/data …`
with the flags and environment of `start()` in `launch.py`. Two rules:

- Once `LAB/data/userdata/statev2.sqlite` exists, `LAB/data/boxa-t3-version`
  must hold the T3 version. `launch.py` writes it in `setup()`. The installer
  never writes to `data/` and refuses a database of unknown version.
- The unmodified `launch.py --json` always starts `runtime-0.1.18`. It does not
  know `selection.json`.

## Layout

```
LAB/host.lock                       the lock launch.py takes, held for a whole install or rollback
LAB/selection.json                  {"schema": 1, "current": name, "previous": name or null}
LAB/pairs/<release>-<16 hex>/       t3, lib/, node_modules/, resource-monitor/ of the official release
    client/                         the packaged client, index.html with one added <meta name="boxa-lab">
    client-release/                 LICENSE, NOTICE.md, BUILD.md, manifest.json, release.json
    pair.json                       versions, digests, settings, size and SHA-256 of every file
LAB/pairs/compiled-0.1.18-<16 hex>/ only pair.json, points to LAB/runtime-0.1.18
LAB/pairs/.staging-<16 hex>/        a pair being built
LAB/runtime-0.1.18/, LAB/data/      what launch.py made, only read
```

Order of an install: lock and process check, remove leftovers, verify and
extract the package, verify and extract the server, adopt the existing runtime
if there is no previous pair, add the settings, write `pair.json`, read the
whole pair again, flush every file and directory, rename the pair into place,
check the processes again, replace `selection.json` by a rename, remove what
nothing selects any more.

## What each check protects against

| Check | Against |
| --- | --- |
| Archive size and SHA-256 from the trust record, on a private copy, before extraction | Truncated or changed download, a package that vouches for itself, a file exchanged after the check |
| Every file against `manifest.json`, client digest against the trust record | Missing, added or changed assets |
| Every file in the build's own `.vite/manifest.json` is there | A file lost before packing. No digest knows it, and T3 answers a request for it with the page |
| `release.json` equals the trust record | A package for another release, server or module set |
| SHA-256 of the official server archive. For a directory, a digest over all its files (`serverTreeSha256`, optional) | Wrong or modified server |
| Same server version and digest as the current pair, same version as the data | A client switch that opens the database with another T3 |
| Only files and directories, no `..`, `.`, absolute path, control character, backslash or duplicate | Writing outside staging, links to other files |
| Text of both modules and T3's calls to them, only in scripts the page can load | A build without a module, a module nobody calls, an unused file with the right text |
| No `boxaLab`, import map or `boxa-chat/wake/lab-…` file | `web_hooks.py` on top of the modules: two wakes, two gates |
| Names with a hash must have the same bytes as in the official and previous client | A browser that mixes assets of two clients (below) |
| Settings complete and valid, no defaults | A client that silently turns a module off. Without `send` in the tag, the module leaves T3 as it is |
| Name in `selection.json` = digest of `pair.json` = digests of all files | Damage or a hand edit in a selected pair |
| `binary` checks and never falls back | Plain T3 or another pair served by surprise |
| Adopted runtime = official files + hooks that match their own names | Adopting a damaged, half patched or plain runtime |
| Processes by `--base-dir LAB/data` or an executable below `LAB` | Switching under a running Lab. A stale `host.pid` or another program called `t3` does not count |

Three facts about T3's server shaped this (`apps/server/src/http.ts`, 0.1.18):

- `assets/<name>-<8 characters>.<ext>` listed in `.vite/manifest.json` is served
  as immutable for a year. Real numbers: 807 of 1,118 paths are identical in
  the packaged and the official client, 3 differ (`index.html`,
  `epub-preview.html`, `.vite/manifest.json`) and none of these is immutable.
- For other files the ETag is size and modification time. The archive has time
  0, so the installer gives extracted files the time of the install. Otherwise
  a same-size change could be answered with 304.
- A missing asset is answered with `index.html` and status 200, so an HTTP
  check would not notice it.

## Tests

`./test-install.sh` creates a container from `debian:bookworm-slim`, installs
only `python3`, disconnects the network, shows that node, npm, npx, pnpm, yarn,
corepack, bun, deno, gcc, cc, g++, clang, make, git, curl and wget are absent
and runs `test_install.py`. Python is 3.11.2. Result: **36 tests, OK**, in four
groups side by side, 98 s with the container.

| Case | Result |
| --- | --- |
| Clean Lab, no earlier runtime | Installed, `previous` is null, rollback refused |
| Existing compiled Lab | Adopted, no byte, time or inode of runtime and data changed |
| Repeat | "Already installed", no byte, time or inode changed |
| Rollback, rollback again, install after a rollback | Compiled Lab, candidate, candidate. The files are not rebuilt |
| Next release | Previous is the last one, older pair removed, `runtime-0.1.18` untouched |
| Truncated, one changed byte, wrong server archive, wrong server version | Refused |
| Missing, changed or extra asset inside an archive the trust record accepts | Refused |
| Script or style lost before packing, so that all digests agree | Refused |
| Symlink, hard link, FIFO, device, `..`, `.`, absolute path, backslash, duplicate, foreign top-level file | Refused, nothing written outside |
| Package with its own `trust.json` and claims in `release.json` | Refused by Boxa's record |
| Settings missing, each key missing, bad origin, port, mode, limit, unknown key | Refused, names the key |
| Either module missing, present but not called, present but not loaded | Refused |
| Official-style client, client with compiled hooks (three forms) | Refused |
| Database of 0.1.16 or without a version | Install, rollback, `check` and `binary` refused |
| Lab running (by data directory, by executable), Lab being started | Refused |
| Damaged current pair (program, module, asset, page, extra file, `pair.json`, settings removed) | `binary` fails without a path, install says to roll back, rollback works, install repairs |
| Damaged previous pair, same kinds plus hook script and plain page | Rollback refused, current pair keeps working |
| No retained pair works | Install proceeds, there is nothing to protect |
| Damaged `selection.json` | Everything refused, nothing guessed |
| SIGKILL at every counted point | 128 points of an install over the compiled Lab, 123 of an update, 13 of a rollback |
| SIGKILL from outside at 40 random moments | Lab works after each |

After every refusal the test compares all bytes, times and inodes in the Lab,
starts the selected (synthetic) server and at the end rolls back to the other
pair. The kill points are every write and flush below the Lab and every line of
the functions that publish, select and clean. The process really dies. After
each kill `selection.json` was the complete old or the complete new one, the
selected pair passed a full check, and the next install finished and left no
leftovers. The switch lies between two neighbouring points: before it the
finished pair is on disk and not selected, after it the new pair works.

`./test-install.sh --mutations` breaks 23 checks one at a time. A test fails for
each of them. In 11 cases the broken installer accepted what it must refuse. In 9
a later layer still refused with another message. In 3 the kill sweep found a
torn selection, a selected pair that did not exist, or leftovers.

## Real package and official server

`./test-install.sh real OFFICIAL.tar.gz PACKAGE.tar.gz TRUST.json`, no server
started. Package `5673fe09…c153` from both builds of part A, server archive
`f0e117ca…75b2`. The compiled Lab was made by the real `web_hooks.py`.

| Step | Result |
| --- | --- |
| Archives | package 80,802,220 bytes, server 197,752,910 bytes |
| Install, two CPUs | 17.5 to 19.7 s |
| Of a 12.4 s install without a runtime to adopt | 4.8 s flushing 4,467 files and directories, 1.9 s decompression |
| Repeat, `check` of both pairs, `binary` | 1.8 s, 2.5 s, 1.8 s |
| Rollback to the compiled Lab, back | 0.8 s, 1.7 s |
| One pair | 545 MB (client 169 MB), `pair.json` 0.6 MB |
| `LAB/pairs` after the first install | 546 MB, the adopted runtime (545 MB) is not copied |
| After a second install of its own | 1,090 MB plus the untouched `runtime-0.1.18` |
| SIGKILL during 6 installs (after 0.3 to 5 s) | No selection made, next install removed the leftover |
| Official client packed as a Lab client | Refused, no modules |
| Compiled Lab client packed as a Lab client | Refused, compiled hooks |
| Existing runtime and data | Unchanged bytes and times |
| Existing runtime after `web_hooks.py` ran again with another preference | Still accepted as previous |
| Install from the unpacked server directory | Works with `serverTreeSha256` = `2b7a315d7aebcfc48ef5981d6cbf879ae9686e29dc71f98effdd075cc47e056a` |

During the install there must be room for the new pair and a temporary copy of
the archive being unpacked, calculated 0.75 GB, beside two finished pairs.

## Simulated

- Lab, data and earlier runtime. The database is a file with a few bytes.
- In `test_install.py` also T3, its server and the client. The module texts are
  the phrases that the check looks for. All of them were found in the real build.
- Delivery is a local directory. The trust record is a file that the test keeps
  elsewhere. Nothing downloads or signs.
- No server, browser, picker or bridge was started. That a page with this tag
  wakes once and sends once is for part C.

## Limits

- **Power loss** is not tested. Files, directories and the selection are flushed
  in the right order. SIGKILL does not prove that a disk honours it.
- **A second user or root** can change a pair after a check. The Lab directory
  must belong to the user and be writable only by them. Processes of other
  users are visible by their arguments, not by their executable. Processes in
  another PID namespace are not visible at all.
- **No protection from the same user.** Whoever can write `pair.json` and
  `selection.json` can also match their digests. `check` finds damage, not an
  attack.
- **No hard links, on purpose.** Two pairs on shared files would be damaged
  together. It costs 0.5 GB per pair and works on any file system. A failed or
  full disk leaves the old selection, but a full disk was not tested.
- **One previous pair.** A changed setting makes a new pair too, so it pushes the
  compiled Lab out of the rollback slot. `runtime-0.1.18` stays on disk, but the
  installer offers no way back to it then.
- **Module check is textual.** It proves that the code and T3's calls are in
  loadable scripts, not that they work. A new T3 or module may need other texts.
- **Settings are copied.** A changed preference needs another install.
- **A server upgrade is refused.** It needs its own path with the data backup.
- The installer checks the compiled Lab against the output format of today's
  `web_hooks.py`. A change there needs a change here.

## Proposal for real use (nothing changed)

`scripts/t3.py`
- Pin the client beside `VERSION` and `SHA256`: release, archive size and
  digest, client digest, modules and `serverTreeSha256`. Both must change in one
  commit. With the tree digest the cached unpacked release can be used and also
  gets the full check it lacks today.
- Fetch the client like the server in `runtime()`, once a channel is chosen.

`scripts/t3-host-lab/launch.py`
- `private_runtime()` returns the server of the checked selection when the owner
  opted in. A failed check stops with the installer's message. It never falls
  back to `runtime-<version>` or plain T3.
- `prepare()` installs, `check_install()` calls the check, a new flag rolls back.
  All of them and `start()` already share `host.lock`.
- Derive the settings from `preferences.desktop()`: picker origin from the
  constant in `picker.py`, `hostComposerMode` "auto" only with `offerHost`, as
  `web_hooks.py` does. A changed preference is a new install, about 20 s and
  0.5 GB. Decide first whether that is acceptable, or serve the settings
  separately.
- Stop rewriting `runtime-<version>` while a source-built client is selected.
- Decide whether the compiled Lab keeps its own rollback slot during a trial.
- Remove the container guard only after a review of the above. Keep
  `back_up_data()` as the only path to another server version.

Also: `test_client.py` needs a counterpart for the packaged client, and
`boxa-lab.js` (Projects button) and the terminal hooks are not in it.
